r"""Compare edge and anime sampling on the same offline RGB sequence.

.\runtime\python.exe -B -X utf8 bench\anime_test.py --quick
.\runtime\python.exe -B -X utf8 bench\anime_test.py

Two timed pairs in ABBA order by default. --quick skips pacing and file writes.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import sys
import time

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = ROOT / "measurements" / "anime"
sys.path.insert(0, str(HERE))
from review_regression import build_mock, PACKET, PROFILE, sha

FPS = 30
WARM, PRE, EVENT = 25, 16, 17
BASE = (56, 77, 100)
HOT = (227, 121, 47)
SIDES = ("left", "top", "right")
MODES = ("edges", "anime")


def cases():
    """Generate each input once. All frames are RGB uint8, full-screen."""
    base = np.full((66,160,3), BASE, np.uint8)
    for name, y0, y1, x0, x1 in [
            ("inner_left", 23, 43, 20, 54), ("inner_right", 23, 43, 106, 140),
            ("inner_top", 9, 22, 56, 104), ("centre", 25, 41, 59, 101),
            ("outer_left", 23, 43, 0, 20)]:
        frame = base.copy()
        frame[y0:y1, x0:x1] = HOT
        yield name, base, frame

    # Small high-contrast shapes on a dark background. The SKA134 has
    # no bottom LEDs; wide subtitles can still overlap deeper side bands.
    sub = base.copy()
    for x in range(33,126,6):
        sub[50:52,x:x+4] = (255,255,255)
        sub[55:57,x+1:x+4] = (247,220,70)
    yield "subtitles", base, sub
    for name, y in (("hud", 11), ("hud_edge", 3)):
        hud = base.copy()
        hud[y:y+2,80:122] = (250,246,236)
        hud[y:y+2,85:121:7] = BASE
        yield name, base, hud

    # A movie cut changes color across the entire screen, not just the centre.
    y, x = np.mgrid[0:66, 0:160]
    first = np.stack((40+x//2, 145-y, 190-y//2), axis=-1).astype(np.uint8)
    second = np.stack((235-x//3, 80+y, 30+x//2), axis=-1).astype(np.uint8)
    yield "film", first, second
    yield "white", base, np.full_like(base, 255)

    # 160x90 (16:9) -> 160x68 (~2.35:1). Content is initially unchanged.
    wide = np.full((90,160,3), BASE, np.uint8)
    bars = wide.copy()
    bars[:11] = bars[-11:] = 0
    yield "letterbox", wide, bars
    inner = bars.copy()
    inner[35:55,25:55] = HOT
    yield "letterbox_left", bars, inner


def schedule():
    frames, slices = [], {}
    for name, base, frame in cases():
        if not frames:
            frames.extend([base] * WARM)
        frames.extend([base] * PRE)
        slices[name] = (len(frames), len(frames)+EVENT)
        frames.extend([frame] * EVENT)
    for frame in frames:
        frame.setflags(write=False)
    return frames, slices


def run(mode, frames, paced):
    engine, _, version = build_mock(ROOT / "src")
    cfg = engine.cfg
    assert cfg["sync_sampling"] == "edges" and cfg["anime_depth"] == 34
    assert cfg["sync_depth"] == 12 and cfg["fps"] == FPS
    cfg.set("sync_sampling", mode)
    assert cfg["sync_sampling"] == mode
    writes = []
    clock = time.perf_counter_ns
    engine.dev._write_all = lambda b: writes.append((clock(), bytes(b)))
    cap = engine.capture
    cap.fullscreen, cap.focus_serial = True, 0
    timeline = []
    epoch = clock()
    for i, frame in enumerate(frames):
        cap.screen_size = (3440,1440) if len(frame)==66 else (1920,1080)
        if i == WARM:
            # Exclude engine startup and source import from timed samples.
            epoch = clock()
            cpu = time.process_time_ns()
        target = epoch + round((i-WARM) * 1e9 / FPS)
        if paced and i >= WARM:
            wait = (target-clock()) / 1e9
            if wait > 0:
                time.sleep(wait)
        cap.frame = frame
        cap.frame_count = i+1
        start = clock()
        cap.last_capture_at = start / 1e9
        # Use identical logical dt and timestamps for the two filters; only
        # the real arrival and mock submit times below are benchmark clocks.
        count = engine._frame(1.+i/FPS, 1./FPS)
        if count != 93 or len(writes) != i+1:
            raise RuntimeError(f"{mode} frame {i}: expected one full 93-LED write")
        submit, packet = writes[-1]
        if not packet.startswith(PACKET) or len(packet)!=285:
            raise RuntimeError(f"{mode} frame {i}: invalid Skydimo payload")
        timeline.append((start, submit, packet, engine.auto_view.get("bounds"), engine._blink_mode))
    cpu = time.process_time_ns() - cpu
    side = engine.layout.side[engine.layout.perm].tolist()
    assert [side.count(code) for code in range(4)] == [21,51,21,0]
    arrival = np.array([x[0] for x in timeline[WARM:]], np.int64)
    submitted = np.array([x[1] for x in timeline[WARM:]], np.int64)
    delay = (submitted-arrival) / 1e6
    intervals = np.diff(submitted) / 1e6
    timing = dict(samples=len(delay), latency_median_ms=float(np.median(delay)),
                  latency_p95_ms=float(np.percentile(delay,95)),
                  fps=float(1000 / intervals.mean()),
                  jitter_p95_ms=float(np.percentile(np.abs(intervals - 1000/FPS), 95)),
                  interval_max_ms=float(intervals.max()),
                  cpu_one_core_pct=float(100 * cpu / (submitted[-1]-arrival[0])))
    origin = timeline[0][0]
    rows = [dict(arrival_ns=a-origin, submit_ns=b-origin, packet=p.hex(),
                 bounds=list(map(int, bounds)), sample_mode=s)
            for a,b,p,bounds,s in timeline]
    return dict(mode=mode, version=version, sides=side, rows=rows, timing=timing)


def metrics(data, slices):
    rows = data["rows"]
    wire = np.frombuffer(b"".join(bytes.fromhex(x["packet"])[6:] for x in rows),
                         np.uint8).reshape(-1,93,3).astype(np.int16)
    side = np.array(data["sides"])
    stats = {}
    for name, (a,b) in slices.items():
        src = wire[a-1]
        event = wire[a:b]
        diff = np.abs(event - src).max(axis=2)
        peaks = {label:int(diff[:,side==k].max()) for k,label in enumerate(SIDES)}
        dest = event[-1]
        amp = np.abs(dest-src).sum()
        t90 = None
        if amp:
            dist = np.abs(event-dest).sum(axis=(1,2))
            t90 = int(np.flatnonzero(dist <= .1*amp)[0])
        stats[name] = dict(peaks=peaks, leds8=int((diff >= 8).sum(axis=1).max()),
                           peak=int(diff.max()), final_peak=int(diff[-1].max()), t90_tick=t90,
                           bounds=rows[b-1]["bounds"], first_affected=np.flatnonzero(
                               diff.max(axis=0)>=8).tolist())
    return stats


def compare(runs, slices):
    summaries = {}
    for run in runs:
        result = metrics(run, slices)
        prev = summaries.setdefault(run["mode"], result)
        if result != prev:
            raise AssertionError("Non-reproducible packet response")
    edges, anime = (summaries[m] for m in MODES)
    failures = []
    for name, intended in [("inner_left","left"),("inner_right","right"),
                           ("inner_top","top"), ("letterbox_left","left")]:
        a, b = edges[name], anime[name]
        if a["peak"] != 0 or b["peaks"][intended] < 8 or b["leds8"] < 2:
            failures.append(name + ": missing isolated inner color response")
        if any(value for k,value in b["peaks"].items() if k != intended):
            failures.append(name + ": unrelated side changed")
    for mode, summary in summaries.items():
        if summary["centre"]["peak"] or summary["letterbox"]["peak"] > 1:
            failures.append(mode + ": centre or black bars affected output")
        if summary["outer_left"]["peaks"]["left"] < 24 or summary["outer_left"]["peaks"]["right"]:
            failures.append(mode + ": outer side lost")
        for case in ("letterbox","letterbox_left"):
            if summary[case]["bounds"] != [11,79,0,160]:
                failures.append(mode + ": letterbox not detected")
        for case in ("film", "white"):
            if min(summary[case]["peaks"].values()) < 24:
                failures.append(mode + ": genuine scene change suppressed")
    for case in ("film","white"):
        x, y = edges[case]["t90_tick"], anime[case]["t90_tick"]
        if x is None or y is None or abs(x-y)>1:
            failures.append(case + ": t90 changed by over one tick")
    for case in ("subtitles", "hud", "hud_edge"):
        if anime[case]["peak"] > max(7,edges[case]["peak"]):
            failures.append(case + ": prominent overlay")
    return summaries, failures


def report(results):
    rows = results["cases"]
    lines = [
        "# Выборка цвета для аниме", "",
        f"Сравнение режимов edges и anime сборки {results['version']} на одинаковых синтетических кадрах. "
        "Стандартная полоса занимает 12% размера изображения, расширенная достигает 34%. "
        "Параметры взяты из bench/frozen-src.json. Профиль SKA134 с яркостью 87%, "
        "порядком RGB и разворотом содержит 21 левый, 51 верхний и 21 правый диод. Нижнего ряда нет.",
        "",
        "## Реакция в отправляемых данных", "",
        "В каждой строке три максимальных отклонения канала RGB в единицах от 0 до 255. "
        "Порядок — слева, сверху, справа. Счётчик ≥8 показывает наибольшее число диодов, на которых одновременно "
        "изменился хотя бы один канал минимум на 8. Сравнение идёт с последним кадром перед изменением.",
        "",
        "| Сценарий | Край | Аниме | Диоды ≥8, край / аниме |",
        "|---|---:|---:|---:|"
    ]
    labels = {
        "inner_left":"Внутри слева", "inner_right":"Внутри справа", "inner_top":"Внутри сверху",
        "centre":"Только центр", "outer_left":"Самый левый край", "subtitles":"Две строки субтитров",
        "hud":"Индикатор в глубине", "hud_edge":"Индикатор у края", "film":"Смена сцены в фильме",
        "white":"Резкий переход к белому", "letterbox":"Появление чёрных полос",
        "letterbox_left":"Внутри слева при полосах"
    }
    def triple(v):
        return " / ".join(str(v["peaks"][side]) for side in SIDES)
    for key, label in labels.items():
        a,b = [rows[mode][key] for mode in MODES]
        lines.append(f"| {label} | {triple(a)} | {triple(b)} | {a['leds8']} / {b['leds8']} |")
    lines += [
        "",
        "Сначала идут 25 кадров прогрева. Для каждого сценария подаётся 16 кадров исходного состояния и "
        "17 кадров изменённого. В первых трёх случаях меняется только цветное поле за обычной полосой. "
        "Четвёртая проба находится глубже обеих полос. Пятая проверяет сам край. "
        "Субтитры и индикаторы имитируются яркими штрихами высотой два пикселя. "
        "Эти примеры не гарантируют подавление любого текста и крупных плашек.",
        "",
        "Основная сетка 160×66 имитирует полноэкранное видео на 3440×1440. В последних двух пробах сетка "
        "160×90 имитирует 1920×1080. После появления чёрных полос высотой 11 строк сверху и снизу "
        "ожидаемая активная область — 160×68, то есть около 2,35:1.",
        "", "## Время отклика на смену сцены", "",
        "t90 отсчитывается от первого изменённого кадра до первой посылки, где сумма абсолютных отклонений RGB "
        "от конечного цвета снизилась на 90%. Один такт равен 1/30 с. Это число включает сглаживание. "
        "Отдельно ниже измерено время обработки одного кадра.",
        "",
        "| Сценарий | t90 края, мс | t90 аниме, мс |", "|---|---:|---:|"
    ]
    for key in ("film","white","outer_left"):
        values = [rows[mode][key]["t90_tick"] for mode in MODES]
        durations = ["—" if v is None else f"{1000*v/FPS:.1f}" for v in values]
        lines.append(f"| {labels[key]} | {durations[0]} | {durations[1]} |")
    lines += [
        "", "## Измерения при 30 кадрах/с", "",
        "Кадры подаются по расписанию с шагом 1/30 с. Логические времена для фильтров одинаковы. "
        "Фактические интервалы в таблице измерены через perf_counter_ns. Отсчёт начинается, когда "
        "уменьшенная RGB-матрица уже доступна движку, и заканчивается на входе в имитацию "
        "SerialDevice._write_all. Проверяется каждый полный пакет из 285 байт. Задержки захвата экрана, "
        "очереди порта, передачи по проводу и света на стене не измерялись.",
        "",
        "Частота рассчитана по интервалам между посылками. Джиттер — абсолютное отклонение интервала от "
        "33,33 мс. CPU — процессное время в процентах от одного ядра. Прогрев не входит в эти измерения.",
        "",
        "| Прогон | Кадры | Медиана, мс | p95, мс | FPS | p95 джиттера, мс | Макс. интервал, мс | CPU, % |",
        "|---|---:|---:|---:|---:|---:|---:|---:|"
    ]
    for n, run in enumerate(results["runs"], 1):
        t = run["timing"]
        lines.append(f"| {n}. {run['mode']} | {t['samples']} | {t['latency_median_ms']:.3f} | "
                     f"{t['latency_p95_ms']:.3f} | {t['fps']:.3f} | {t['jitter_p95_ms']:.3f} | "
                     f"{t['interval_max_ms']:.3f} | {t['cpu_one_core_pct']:.2f} |")
    lines += ["","Объединены замеры каждого режима без пауз между прогонами в расчёте интервалов.", ""]
    for mode in MODES:
        t=results["pooled"][mode]
        lines.append(f"- {mode} — медиана {t['median_ms']:.3f} мс, p95 {t['p95_ms']:.3f} мс, {t['fps']:.3f} FPS.")
    lines += [
        "", "## Повтор", "",
        "Первая команда выполняет короткую проверку без ожидания и без записи файлов. Вторая проводит "
        "два парных замера с обратным порядком во второй паре и обновляет отчёт.",
        "", "~~~powershell", r".\runtime\python.exe -B -X utf8 bench\anime_test.py --quick",
        r".\runtime\python.exe -B -X utf8 bench\anime_test.py", "~~~", "",
        "results.json содержит числовые результаты, контрольные суммы и индексы сценариев. "
        "traces.json.gz содержит контрольные суммы входных RGB, временные метки, границы и полные пакеты "
        "в шестнадцатеричном виде. Реальные приложения, настройки и COM не используются."
    ]
    if results["failures"]:
        lines += ["","## Отклонения", ""] + ["- "+f for f in results["failures"]]
    return "\n".join(lines)+"\n"


def aggregate(runs):
    stats = {}
    for mode in MODES:
        groups = [r["rows"][WARM:] for r in runs if r["mode"]==mode]
        delay = np.array([x["submit_ns"]-x["arrival_ns"] for g in groups for x in g])/1e6
        periods = [dt for g in groups for dt in np.diff([x["submit_ns"] for x in g])]
        stats[mode] = dict(median_ms=float(np.median(delay)),
                           p95_ms=float(np.percentile(delay,95)), fps=float(1e9/np.mean(periods)))
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true", help="check synthetic examples only")
    args = parser.parse_args()
    frames, slices = schedule()
    runs = []
    for mode in (MODES if args.quick else MODES + MODES[::-1]):
        result = run(mode, frames, not args.quick)
        runs.append(result)
        if not args.quick:
            print(mode, result["timing"], flush=True)
    summaries, failures = compare(runs, slices)
    for case in slices:
        print(case, *(list(summaries[x][case]["peaks"].values()) for x in MODES),
              *(summaries[x][case]["t90_tick"] for x in MODES))
    if not args.quick:
        pooled = aggregate(runs)
        print("pooled",pooled)
        versions = [ROOT/"src"/"ambiluz"/f for f in ("engine.py","anime.py","config.py","layout.py",
                     "sampling.py","aspect.py","signal_filters.py","color_pipeline.py","device.py")]
        versions.extend([Path(__file__).resolve(), HERE/"review_regression.py", PROFILE])
        traces = dict(frames=[hashlib.sha256(f.tobytes()).hexdigest() for f in frames], runs=runs)
        zipped = gzip.compress(json.dumps(traces, separators=(",",":")).encode(), mtime=0)
        brief = []
        for r in runs:
            packets = b"".join(bytes.fromhex(x["packet"]) for x in r["rows"])
            brief.append(dict(mode=r["mode"], timing=r["timing"], packet_sha256=hashlib.sha256(packets).hexdigest()))
        for mode in MODES:
            if len({b["packet_sha256"] for b in brief if b["mode"]==mode}) != 1:
                failures.append(mode + ": repeated packets differ")
        results = dict(version=runs[0]["version"], warmup=WARM, slices=slices, runs=brief, pooled=pooled,
                       cases=summaries, failures=failures, traces_sha256=hashlib.sha256(zipped).hexdigest(),
                       sources={f.name:sha(f) for f in versions})
        OUT.mkdir(exist_ok=True, parents=True)
        (OUT/"traces.json.gz").write_bytes(zipped)
        (OUT/"results.json").write_text(json.dumps(results,indent=2)+"\n",encoding="utf8")
        (OUT/"REPORT.md").write_text(report(results), encoding="utf8")
    print("FAIL" if failures else "PASS", failures)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
