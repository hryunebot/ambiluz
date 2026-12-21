"""Create a fixed reduced RGB capture stream. Never opens a screen or camera."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
FPS = 30
RGB = HERE / "input.npz"
MANIFEST = HERE / "scenarios.json"


def generate():
    frames, rows, scenes = [], [], []
    seq = focus = 0
    clock = -1 / FPS
    base = np.full((66, 160, 3), 61, np.uint8)

    def put(img, n=1, *, full=False, switch=False, fresh=True, missing=False, gap=0.):
        nonlocal clock, seq, focus
        focus += switch
        for j in range(n):
            seq += fresh and not missing
            clock += 1/FPS + (gap if not j else 0)
            rows.append([round(clock, 9), seq, focus, int(full), int(missing)])
            frames.append(img.copy())

    def start(tag, stable="all", initial=None, *, full=False, note=""):
        scene = {"id": tag, "stable": stable, "note": note, "start": len(rows)}
        scenes.append(scene)
        put(base if initial is None else initial, 24 if len(scenes) == 1 else 12, full=full)
        scene["onset"] = len(rows)

    def end(final=None, *, full=False, duration=12, response=None):
        scenes[-1].update(stop=len(rows), response=response)
        if final is None:
            put(base, duration, full=full)
        else:
            put(final, duration, full=full)
        scenes[-1].update(end=len(rows))

    # The clock and raster are fixed; no source image is read from the machine.
    start("scroll", "right", note="Bright and dark text rows move up the left pane. Only the untouched right edge is scored.")
    for i in range(24):
        page = base.copy()
        y = np.arange(66)[:, None]
        page[:, :76] = np.where((y + i*5) % 15 < 4, 183, 48)[:, :, None]
        put(page)
    end()

    for name, window, color, length in [
        ("thumbnails", (46, 66, 129, 160), 218, 3),
        ("notification", (48, 64, 137, 160), 235, 2),
        ("notification_dark", (46, 64, 136, 160), 0, 4),
        ("tab_18_of_21", (0, 57, 0, 80), 0, 5),
        ("reload_white", (0, 66, 0, 160), 255, 3),
        ("reload_black", (0, 66, 0, 160), 0, 2),
        ("reload_corner", (0, 16, 135, 160), 142, 3),
    ]:
        note = "Short overlay on an otherwise unchanged desktop. The intended bias is to suppress this excursion."
        if name == "tab_18_of_21":
            note = "A synthetic 157 ms repaint, sampled at 30 Hz. Samples at 0..133.3 ms are dark. First restored sample at 166.7 ms. One additional zone has only 3/22 coverage."
        start(name, note=note)
        img = base.copy()
        a,b,c,d = window
        img[a:b,c:d] = color
        put(img, length)
        end()

    vm = base.copy()
    vm[:, :80] = (116, 151, 194)
    vm[:8, :80] = (97, 134, 173)
    for name in ("vmware_close", "vmware_close_and_popup"):
        start(name, "right", vm, note="Close a left-half window with focus change. Right-side change is unwanted. Fullscreen remains false.")
        closing = base.copy()
        closing[:, :80] = 0
        if name.endswith("popup"):
            closing[:15, 138:] = 174
        put(closing, 2, switch=True)
        end(base, duration=19, response="left")

    start("duplicate_capture", note="One popup sample, then two repeats with the same capture ID.")
    overlay = base.copy()
    overlay[49:65,139:160] = 211
    put(overlay)
    put(overlay, 2, fresh=False)
    end()
    start("missing_capture", note="Two missing captures on a static desktop.")
    put(base, 2, missing=True)
    end()
    start("late_capture", note="Inject an extra 120 ms stop before a one-sample popup. This gap is excluded from normal cadence statistics.")
    put(overlay, gap=.12)
    end()

    for name, color, full in [
        ("real_white", (255,255,255), False),
        ("real_black", (0,0,0), False),
        ("film_cut", (11,209,120), True),
        ("film_black", (0,0,0), True),
    ]:
        start(name, "none", full=full, note="Sustained legitimate full-field change.")
        dest = np.full_like(base, color)
        end(dest, full=full, duration=17, response="all")

    start("true_dark_panel", "right", note="Left panel becomes black and stays black. Right edge must not change.")
    panel = base.copy()
    panel[:, :80] = 0
    end(panel, duration=20, response="left")
    start("aspect_changes", full=True, note="Same gray picture with side bars. 3440x1440 to 4:3 to 16:9 to 3440x1440.")
    scenes[-1]["formats"] = []
    for x, label in [(36, "4:3"), (20, "16:9"), (0, "3440×1440")]:
        picture = base.copy()
        if x:
            picture[:, :x] = picture[:, -x:] = 0
        scenes[-1]["formats"].append([len(rows), label])
        put(picture, 12, full=True)
    end(full=True)
    return np.stack(frames), np.array(rows, dtype="<f8"), scenes


def make():
    if RGB.exists() or MANIFEST.exists():
        raise SystemExit("Fixed inputs already exist. Keep both files for paired replays.")
    frames, records, scenes = generate()
    np.savez_compressed(RGB, rgb=frames, meta=records)
    manifest = dict(format="ambiluz-synthetic-1", fps=FPS, width=3440, height=1440,
                    frame_shape=list(frames.shape), meta=["seconds", "capture_id", "focus_id", "fullscreen", "missing"],
                    synthetic=True, sha256=hashlib.sha256(RGB.read_bytes()).hexdigest(), scenes=scenes)
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
    print(len(frames), "frames", len(scenes), "scenarios", RGB.stat().st_size, "bytes", manifest["sha256"])


if __name__ == "__main__":
    make()
