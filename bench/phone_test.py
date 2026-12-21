"""Exercise phone calibration on two deterministic synthetic MP4 files.

Default: read the bundled pair and verify the whole decode/fit chain.
Pass --generate to replace only the generated examples and their report.
No capture device, window, physical output or saved profile is involved.
"""
import argparse
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ambiluz import calibration
from ambiluz.video_fit import PERIOD, STEPS, fit_video
from ambiluz.video_reader import read_clip

OUT = ROOT / "measurements" / "phone"
SCREEN = (.12, .30, .38, .70)
WALL = (.62, .30, .88, .70)
FPS = 30
PAD = 1.5
DURATION = 2 * PAD + len(STEPS) * PERIOD
FRAMES = round(DURATION * FPS)
BIAS = np.array([1., .78, .62])
SEED = 202612
BLACK = (0, 0, 0)


def template(stage):
    """Flat labels outside the measured regions, without GUI or system fonts."""
    glyphs = {
        "A": (2,5,7,5,5), "B": (6,5,6,5,6), "C": (7,4,4,4,7), "E": (7,4,6,4,7),
        "L": (4,4,4,4,7), "N": (9,13,11,9,9), "R": (6,5,6,5,5), "S": (7,4,7,1,7),
        "T": (7,2,2,2,2), "W": (17,17,21,21,10), " ": (0,0,0,0,0)
    }
    image = np.empty((180, 320, 3), np.uint8)
    image[:] = (13, 19, 30)
    for x in (16, 176):
        image[28:144, x-2:x+130] = (71, 85, 106)
    for text, cx, top in (("SCREEN", 80, 10), ("WALL", 240, 10), ("TEST "+stage, 160, 158)):
        strips = []
        for char in text:
            values = np.array(glyphs[char])[:, None]
            width = max(3, int(values.max()).bit_length())
            bits = (values >> np.arange(width-1, -1, -1)) & 1
            strips += [bits, np.zeros((5, 1), int)]
        mask = np.hstack(strips)[:, :-1].repeat(2, axis=0).repeat(2, axis=1).astype(bool)
        h, w = mask.shape
        x = cx - w // 2
        image[top:top+h, x:x+w][mask] = (189, 207, 231) if top == 10 else (105, 213, 178)
    return image


def simulate(profile, stage):
    # Same scene and noise in both takes. Only the wall correction and
    # caption change. The asymmetric gains are synthetic, not a device model.
    frame = template(stage)
    gray = calibration.ANCHORS["gray"]
    patches = np.array([gray] + [calibration.ANCHORS.get(k, BLACK) for k in STEPS], np.float32)
    corrected = calibration.correct(patches, patches.copy(), calibration.table(profile))
    rng = np.random.default_rng(SEED)
    led = corrected[0].copy()
    y, x = np.mgrid[-1:1:112j, -1:1:128j]
    wall_gain = (.50 * (1 - .09 * (x*x + y*y)))[:, :, None] * BIAS
    for n in range(FRAMES):
        key = int(np.floor((n/FPS - PAD) / PERIOD + 1.e-8))
        index = 1 + key if 0 <= key < len(STEPS) else 0
        # Four frames of transport delay followed by a first-order ramp.
        led_key = int(np.floor(((n-4)/FPS - PAD) / PERIOD + 1.e-8))
        target = corrected[1 + led_key if 0 <= led_key < len(STEPS) else 0]
        led += .65 * (target - led)
        jitter = rng.normal(0, .6, (2, 3))
        screen = 5 + .8 * patches[index] + jitter[0]
        wall = [9, 8, 7] + wall_gain * led + jitter[1]
        frame[30:142, 16:144] = np.rint(screen).clip(0, 255)
        frame[30:142, 176:304] = np.rint(wall).clip(0, 255)
        yield frame.tobytes()


def encode(path, profile, stage):
    # Use the very same trusted local installation as the reader.
    from ambiluz.video_reader import _find_ffmpeg
    exe = _find_ffmpeg(path.parent)
    command = [str(exe), "-hide_banner", "-nostdin", "-loglevel", "error", "-n",
               "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", "320x180",
               "-framerate", str(FPS), "-i", "pipe:0", "-an", "-c:v", "libx264",
               "-preset", "veryfast", "-crf", "14", "-threads", "1", "-filter_threads", "1",
               "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(path)]
    with subprocess.Popen(command, stdin=subprocess.PIPE, cwd=exe.parent,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        try:
            for rgb in simulate(profile, stage):
                proc.stdin.write(rgb)
            proc.stdin.close()
            code = proc.wait(timeout=45)
            if code:
                raise subprocess.CalledProcessError(code, command)
        finally:
            if proc.poll() is None:
                proc.kill()


def verify(path, profile):
    preview = read_clip(path)
    assert preview.dtype == np.uint8 and preview.ndim == 3 and preview.shape[-1] == 3
    h, w = preview.shape[:2]
    assert w * 9 == h * 16
    t, screen, wall = read_clip(path, SCREEN, WALL)
    assert screen.shape == wall.shape == (len(t), 3)
    assert np.allclose(t, np.arange(len(t)) / 12) and abs(len(t) / 12 - DURATION) < .1
    untouched = calibration.normalize(profile)
    report = fit_video(t, screen, wall, profile)
    assert untouched == profile, "fit_video changed its input profile"
    assert report["draft"] == calibration.normalize(report["draft"])
    assert [r["key"] for r in report["rows"]] == list(calibration.ANCHORS)
    assert abs(report["start"] - PAD) <= .125
    assert all(row["usable"] for row in report["rows"]), "Dropped a synthetic patch"
    assert abs(np.mean([row["error"] for row in report["rows"]]) - report["error"]) <= .0011
    assert 0 <= report["error"] <= 100
    assert all(0 <= r["error"] <= 100 for r in report["rows"])
    print(path.name, "start", report["start"], "samples", len(t), "error", report["error"],
          "adjusted", sum(r["adjusted"] for r in report["rows"]), "warnings", report["warnings"])
    return report, len(t)


def rejects(folder, path):
    bad = folder / "broken.mp4"
    bad.write_bytes(b"\0\0\0\x18ftypisom\0\0\x02\0isomiso2")
    gap = (.48, .33, .52, .67)
    reasons = {}
    for what, run, expected in [
            ("Повреждённый MP4", lambda: read_clip(bad), {"video_decode"}),
            ("Координата вне кадра", lambda: read_clip(path, SCREEN, (.62,.30,1.4,.70)), {"video_roi"}),
            ("Одна зона дважды", lambda: fit_video(*read_clip(path, SCREEN, SCREEN), {}), {"wall", "video_roi"}),
            ("Вместо стены выбран фон", lambda: fit_video(*read_clip(path, SCREEN, gap), {}), {"wall"})]:
        try:
            run()
        except ValueError as exc:
            if str(exc) not in expected:
                raise
            reasons[what] = str(exc)
        else:
            raise AssertionError(f"Expected rejection: {what}")
    return reasons


def describe(files, a, b, count, rejected):
    adjusted = sum(r["adjusted"] for r in a["rows"])
    diffs = [x["error"] - y["error"] for x, y in zip(a["rows"], b["rows"])]
    delta = a["error"] - b["error"]
    rel = 100 * delta / a["error"]
    lines = [
        "# Проба калибровки по двум синтетическим роликам", "",
        f"Средняя ошибка оттенка снизилась с **{a['error']:.3f}%** до **{b['error']:.3f}%**. "
        f"Разница составила {delta:.3f} п. п., или {rel:.1f}% от первой оценки. "
        f"Первая проверка предложила поправки для {adjusted} из {len(a['rows'])} образцов.",
        f"Все {len(diffs)} образцов прошли проверку качества в обоих роликах. "
        f"Снижение ошибки — {sum(d>0 for d in diffs)}, без изменений — {sum(d==0 for d in diffs)}, "
        f"рост ошибки — {sum(d<0 for d in diffs)}.",
        "",
        "Оба примера сгенерированы программно. Телефон, помещение и физическая лента не участвовали в проверке. "
        "Эта метрика сравнивает доли RGB. Она не измеряет яркость, задержку ленты или точность цветопередачи по стандарту ΔE.",
        "",
        "## Как повторить в окне калибровки", "",
        "1. В отдельном тестовом профиле с нулевыми ручными поправками выбери первый ролик before.mp4 (TEST A).",
        "2. Отметь прямоугольник внутри левого поля SCREEN и второй внутри правого поля WALL. Не захватывай подписи и рамки. "
        "В тесте экран занимает 12–38% ширины, стена 62–88%. Обе области идут от 30 до 70% высоты.",
        "3. Получи черновик поправок. Для повторной проверки выбери after.mp4 (TEST B) и те же области. "
        "Во втором примере уже учтён первый черновик. Не сохраняй пробные поправки на своём устройстве.",
        "",
        "Оба файла содержат H.264, 320×180, 30 кадров/с, без звука. "
        f"Длительность каждого {DURATION:g} с, включая {PAD:g} с серого поля до и после последовательности. "
        f"Частота анализа — 12 Гц, число отсчётов для каждого ролика — {count}. "
        f"Обнаруженное начало последовательности в A и B — {a['start']:.4f} с и {b['start']:.4f} с.",
        "",
        "## Условия сравнения", "",
        f"Последовательность из {len(STEPS)} шагов по {PERIOD:g} с берётся из video_fit.STEPS. "
        "Модель экрана даёт 80% исходных значений плюс фон (5, 5, 5). Модель отражения даёт до 50% "
        "с ослаблением к краям, множителями RGB (1, 0.78, 0.62), фоном (9, 8, 7), "
        "задержкой на 4 кадра и плавным выходом на новый уровень. "
        f"Шум в обеих записях одинаковый. Стандартное отклонение — 0,6, начальное значение генератора — {SEED}. "
        "Для B только к цветам подсветки применена calibration.correct с черновиком A. "
        "Программа заново декодирует B и независимо оценивает получившийся цвет.",
        "",
        "После вычитания фона каждый RGB делится на сумму своих каналов. Ошибка в процентах равна "
        "50 × сумме абсолютных разностей трёх долей. Итог — среднее для пригодных образцов. "
        "В последнем столбце показаны поправки первого черновика в порядке RGB.",
        "",
        "| Образец | Ошибка A, % | Ошибка B, % | Поправки A |", "|---|---:|---:|---|"
    ]
    for r, s in zip(a["rows"], b["rows"]):
        trim = ", ".join(f"{v:+d}" for v in a["draft"][r["key"]])
        lines.append(f"| {r['key']} | {r['error']:.3f} | {s['error']:.3f} | {trim} |")
    lines += ["", "Предупреждения программы для A — " + (", ".join(a["warnings"]) or "нет") +
              ", для B — " + (", ".join(b["warnings"]) or "нет") + ". Код limit означает, что шаг коррекции ограничен.",
              "", "## Проверки отказа", ""]
    lines += [f"- {k} — {v}" for k, v in rejected.items()]
    lines += ["", "## Повтор из каталога программы", "",
              "Первая команда проверяет готовую пару. Вторая заново создаёт оба тестовых файла и этот отчёт. "
              "Нужен доступный приложению локальный FFmpeg, для генерации — с кодировщиком libx264.",
              "", "~~~powershell", r".\runtime\python.exe -B -X utf8 bench\phone_test.py",
              r".\runtime\python.exe -B -X utf8 bench\phone_test.py --generate", "~~~", "",
              "Контрольные суммы SHA-256 приведены для этой пары. При смене версии кодировщика байты могут измениться.", ""]
    for f in files:
        lines.append(f"- {f.name} — {hashlib.sha256(f.read_bytes()).hexdigest()}")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generate", action="store_true", help="replace synthetic examples and report")
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix="synthetic-", dir=OUT) as scratch:
        folder = Path(scratch)
        pair = folder if args.generate else OUT
        first, second = pair / "before.mp4", pair / "after.mp4"
        initial = calibration.normalize({})
        if args.generate:
            encode(first, initial, "A")
        before, n = verify(first, initial)
        assert initial != before["draft"]
        if args.generate:
            encode(second, before["draft"], "B")
        after, m = verify(second, before["draft"])
        assert m == n
        assert after["error"] < before["error"], "No improvement on the synthetic second take"
        rejected = rejects(folder, first)
        print("Rejected", rejected)
        if args.generate:
            report = describe((first,second), before, after, n, rejected)
            md = folder / "REPORT.md"
            md.write_text(report, encoding="utf-8")
            for f in (first, second, md):
                dest = OUT / f.name
                if not dest.is_file() or dest.stat().st_size != f.stat().st_size or f.read_bytes() != dest.read_bytes():
                    f.replace(dest)
        print("PASS", f"{before['error']:.3f}% -> {after['error']:.3f}%")


if __name__ == "__main__":
    main()
