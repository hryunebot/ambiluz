r"""Offline site decisions and synthetic LED packets, no browser or hardware.

Run from the portable root with runtime\python.exe -B -X utf8 bench\site_test.py
Append --check to skip all report writes.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import time

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = ROOT / "measurements" / "sites"
sys.path[:0] = [str(HERE), str(ROOT / "src")]
from review_regression import build_mock, PACKET
from ambiluz.site_policy import SiteDelay, decide
from ambiluz.site_rules import address_host, valid_rules

# Independent expectations. No navigation, UI access, DNS or actual media.
ANIME = ("old.yummyani.me", "old.yummy-ani.me", "yummyanime.tv",
         "anitube.in.ua", "anihub.in.ua", "animevost.org")
CINEMA = ("filmix.gg", "filmix.me", "hdrezka.ag", "rezka.ag")
A = ("anime", "site")
E = ("edges", "site")
UNKNOWN = ("edges", "unknown")
UNAVAILABLE = ("edges", "unavailable")


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def check_policy():
    counts = Counter()

    def check(group, field, expected, *, overrides=None, title=False, fallback=False):
        # The title input is the result of a hypothetical keyword match.
        actual = decide(address_host(field), valid_rules(overrides or {}), title, fallback)
        require(actual == expected, f"{group} case {counts[group]+1} failed")
        counts[group] += 1

    for host in ANIME:
        check("anime", "https://" + host + "/watch", A)
    for host in CINEMA:
        check("cinema", host + "/аниме", E, title=True, fallback=True)
    for host, expected in ((ANIME[2], A), (CINEMA[0], E)):
        check("subdomain", "https://WWW." + host.upper() + ":443/", expected)
    # A known host, including an unlisted host, takes priority over a title hit.
    check("unknown", "watch.example/аниме", UNKNOWN)
    check("unknown", "watch.example/", UNKNOWN, title=True, fallback=True)
    check("unknown", "watch.example/аниме?next=" + ANIME[0], UNKNOWN,
          title=True, fallback=True)
    for name in (ANIME[0] + ".example", "not" + ANIME[2],
                 ANIME[3].replace("a", "а", 1)):  # Cyrillic look-alike
        check("spoof", "https://" + name + "/", UNKNOWN, title=True, fallback=True)
    check("spoof", "https://" + ANIME[0] + "@watch.example/", UNAVAILABLE)
    # Simulate one embedded Kodik player referenced from different top-level
    # pages. Only the top address field is supplied; no DOM or iframe lookup.
    player = "kodik.example/embed/42"
    for host, target in ((ANIME[0], A), (CINEMA[0], E)):
        check("shared_player", host + "/watch?iframe=" + player, target)
    check("shared_player", player, UNKNOWN)
    custom = {ANIME[0]: "edges", CINEMA[0]: "anime", "watch.example": "anime"}
    for host, target in ((ANIME[0], E), (CINEMA[0], A), ("watch.example", A)):
        check("override", host, target, overrides=custom)
    check("override", ANIME[0], A)
    check("override", CINEMA[0], E)
    check("override", "watch.example", UNKNOWN)
    check("no_address", "", UNAVAILABLE, title=True)
    check("no_address", "", ("anime", "title"), title=True, fallback=True)
    check("no_address", "", ("edges", "title"), fallback=True)
    return dict(counts)


def check_delay():
    """Measure both directions on a virtual clock with 10 ms resolution."""
    delay = SiteDelay()
    delay.update(0., *E)
    measured = []
    for start, old, new in ((1000, E, A), (3000, A, E)):
        for elapsed in range(0, 200, 10):
            result = delay.update((start+elapsed)/1000, *new)
            require(result[0] == old[0], "Short switch changed mode")
        require(delay.update((start+200)/1000, *old) == old, "Cancellation failed")
        first = None
        for elapsed in range(0, 501, 10):
            result = delay.update((start+300+elapsed)/1000, *new)
            if result == new and first is None:
                first = elapsed
            require(result[0] == (old if first is None else new)[0], "Unstable mode")
        require(result == new and 390 <= first <= 410, "Unexpected dwell")
        measured.append(first)
    return dict(ignored_200ms=2, applied_500ms=2,
                enter_ms=measured[0], exit_ms=measured[1])


def check_packets():
    """A fixed rim and an inner patch, one engine and one mock output."""
    engine, writes, version = build_mock(ROOT / "src")
    from ambiluz.layout import LEFT, RIGHT, TOP
    engine.cfg.set("sync_sampling", "auto")
    fps = engine.cfg["fps"]
    require(fps == 30, "Expected 30 Hz mock profile")
    cap = engine.capture
    cap._want = True  # Accept _publish directly, without starting capture.
    delay = SiteDelay()
    base = np.full((66, 160, 3), (56, 77, 100), np.uint8)
    patch = base.copy()
    patch[23:43, 20:54] = (227, 121, 47)
    base.flags.writeable = patch.flags.writeable = False
    side = None
    reference = None
    other_max = brief_max = 0

    def segment(host, image, frames, final, brief=False):
        nonlocal other_max, brief_max
        previous = None
        if brief:
            previous = np.frombuffer(writes[-1], np.uint8, offset=len(PACKET)).astype(int)
        choice = decide(address_host(host), {})
        for _ in range(frames):
            tick = len(writes)
            now = 1. + tick/fps
            mode, reason = delay.update(now, *choice)
            cap._publish(cap._gen, image, (3440, 1440), True, 1, 1,
                         time.perf_counter(), opening=(1, True),
                         anime_hint=mode == "anime", sampling_reason=reason)
            require(cap.frame_count == tick+1, "Capture rejected synthetic frame")
            sent = engine._frame(now, 1./fps)
            require(engine.active_sampling == mode and engine.sampling_reason == reason,
                    "Sampling metadata lost")
            require(sent == 93 and len(writes) == tick+1 and len(writes[-1]) == 285
                    and writes[-1].startswith(PACKET), "Invalid mock packet")
            if brief:
                require(mode == final, "Short visit propagated to output")
            rgb = np.frombuffer(writes[-1], np.uint8, offset=len(PACKET)).reshape(93, 3)
            if previous is not None:
                brief_max = max(brief_max, int(np.abs(rgb.ravel() - previous).max()))
            if reference is not None:
                delta = np.abs(rgb.astype(int) - reference)
                other_max = max(other_max, int(delta[side != LEFT].max()))
        require(engine.active_sampling == final, "Wrong settled mode")
        return rgb.astype(int)

    reference = segment(CINEMA[0], base, 36, "edges")
    side = engine.layout.side[engine.layout.perm]
    require([int((side == code).sum()) for code in (LEFT, TOP, RIGHT)] == [21, 51, 21],
            "Unexpected reference geometry")
    plain = segment(CINEMA[0], patch, 24, "edges")
    brief_on = segment(ANIME[0], patch, 6, "edges", brief=True)
    segment(CINEMA[0], patch, 15, "edges")
    lit = segment(ANIME[0], patch, 42, "anime")
    brief_off = segment(CINEMA[0], patch, 6, "anime", brief=True)
    segment(ANIME[0], patch, 15, "anime")
    restored = segment(CINEMA[0], patch, 42, "edges")

    def left_delta(rgb):
        return int(np.abs(rgb[side == LEFT] - reference[side == LEFT]).max())

    require(max(left_delta(plain), left_delta(brief_on), left_delta(restored)) <= 1,
            "Edge mode responded to inner patch")
    require(min(left_delta(lit), left_delta(brief_off)) >= 20, "No inner response")
    require(other_max <= 1, "Changes outside left edge")
    require(brief_max <= 1, "Short visit changed output colors")
    return dict(version=version, fps_virtual=fps, packets=len(writes),
                leds=93, bytes_per_packet=285, left_edges=left_delta(plain),
                left_anime=left_delta(lit), left_restored=left_delta(restored),
                other_sides_peak=other_max, short_visit_peak=brief_max)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify without writing reports")
    args = parser.parse_args()
    counts = check_policy()
    timing = check_delay()
    wire = check_packets()
    summary = dict(input="synthetic", output="memory", passed=sum(counts.values()),
                   policy=counts, dwell=timing, packets=wire)
    if args.check:
        print(f"Site checks OK: {summary['passed']} decisions, {wire['packets']} mock packets")
        return
    report = f"""# Prism {wire['version']} · выбор режима по сайту

Синтетический тест. Строки адреса Opera и совпадение слова в заголовке заданы в памяти.
Реальная Opera, чтение адреса через Windows, сеть, захват экрана и физическая лента не проверялись.

- Проверили выбор режима в {sum(counts.values())} сценарии, включая {counts['anime']} сайтов аниме и {counts['cinema']} киносайта.
- На неизвестном сайте совпадение в заголовке и пути не включило аниме. Проверены подмены домена, поддомены, приоритет локальных исключений и отсутствие адреса.
- В двух примерах с одной и той же ссылкой на встроенный плеер Kodik режим определила основная страница. Сам плеер не запускался.
- Краткие переходы на 200 мс в обе стороны проигнорированы. При удержании 500 мс вход в аниме занял {timing['enter_ms']} мс, выход {timing['exit_ms']} мс по модельным часам с шагом 10 мс.

## Проверка выходных пакетов

При постоянной внешней кайме меняется только внутренняя область слева. Сигнал после задержки передан в
`_publish`, далее обычный движок собрал {wire['packets']} пакетов по 285 байт для 93 светодиодов SKA134.
Запись в порт заменена записью в память. Частота модельных часов 30 Гц.

| Максимальное изменение канала относительно фона | Из 255 |
| --- | ---: |
| Слева, обычные края | {wire['left_edges']} |
| Слева, аниме | {wire['left_anime']} |
| Слева, возврат к краям | {wire['left_restored']} |
| Сверху и справа за весь опыт после прогрева | {wire['other_sides_peak']} |

На коротких переходах максимальное изменение любого канала относительно последнего пакета перед переходом составило {wire['short_visit_peak']} из 255.

Повтор без записи отчётов из корня сборки через `runtime\\python.exe -B -X utf8 bench\\site_test.py --check`.
"""
    OUT.mkdir(parents=True, exist_ok=True)
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    (OUT / "summary.json").write_text(text + "\n", encoding="utf-8")
    (OUT / "REPORT.md").write_text(report, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
