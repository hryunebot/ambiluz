"""Windows GDI reduction benchmark using only a synthetic, in-memory source.

From the project root: python -B -X utf8 bench/gdi_memory.py
The four isolated workers run baseline, Studio, Studio, baseline (ABBA).
Time starts immediately before _GDI.grab() and ends after it returns RGB.
Desktop acquisition, DXGI, frame pacing, LED processing and I/O are excluded.
"""

import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
WIDTH, HEIGHT = 3440, 1440
ORDER = ("baseline", "src", "src", "baseline")
WARMUP, SAMPLES = 8, 64
PATTERNS = ("rgb_bars", "pillarbox_16_9", "letterbox", "quadrants")
BARS = (0xff0000, 0x00ff00, 0x0000ff, 0x00ffff, 0xff00ff, 0xffff00, 0xffffff, 0x000000)
QUADS = (0x1155cc, 0xf79737, 0x22ee77, 0xdd3388)


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


class Source:
    """Stand in for the two user32 calls used by _GDI, with no desktop handle."""

    def __init__(self, cap):
        gdi = self.gdi = cap._gdi32
        gdi.GetObjectType.argtypes = [wintypes.HGDIOBJ]
        gdi.GetObjectType.restype = wintypes.DWORD
        gdi.GetCurrentObject.argtypes = [wintypes.HDC, wintypes.UINT]
        gdi.GetCurrentObject.restype = wintypes.HGDIOBJ
        self.dc = gdi.CreateCompatibleDC(None)  # New memory DC, initially a 1 x 1 bitmap.
        self.bitmap = self.old = None
        self.opened = self.released = 0
        try:
            check(self.dc and gdi.GetObjectType(self.dc) == 10, "expected OBJ_MEMDC")
            info = cap._BIH(ctypes.sizeof(cap._BIH), WIDTH, -HEIGHT, 1, 32, 0, 0, 0, 0, 0, 0)
            bits = ctypes.c_void_p()
            self.bitmap = gdi.CreateDIBSection(self.dc, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
            check(self.bitmap and bits.value, "memory source allocation failed")
            self.old = gdi.SelectObject(self.dc, self.bitmap)
            check(self.old and gdi.GetCurrentObject(self.dc, 7) == self.bitmap, "DIB not selected")
            self.pixels = np.ctypeslib.as_array(
                ctypes.cast(bits, ctypes.POINTER(ctypes.c_uint32)), (HEIGHT, WIDTH))
        except Exception:
            self.close()
            raise

    def GetDC(self, hwnd):
        check(hwnd is None and self.gdi.GetObjectType(self.dc) == 10, "unexpected DC request")
        self.opened += 1
        return self.dc

    def ReleaseDC(self, hwnd, dc):
        check(hwnd is None and dc == self.dc, "unexpected DC release")
        self.released += 1
        return 1

    def close(self):
        if self.dc:
            self.gdi.GdiFlush()
            if self.old:
                self.gdi.SelectObject(self.dc, self.old)
            if self.bitmap:
                self.gdi.DeleteObject(self.bitmap)
            self.gdi.DeleteDC(self.dc)
            self.dc = None


def paint(pixels, pattern):
    # 0x00RRGGBB as little-endian, top-down BGRX pixels in a 32-bit BI_RGB DIB.
    if pattern == "rgb_bars":
        for i, color in enumerate(BARS):
            pixels[:, i*430:(i+1)*430] = color
    elif pattern == "pillarbox_16_9":
        pixels.fill(0)
        pixels[:, 440:3000] = 0x2ac0f4
    elif pattern == "letterbox":
        pixels.fill(0)
        pixels[180:1260, :] = 0xef6436
    else:
        pixels[:720, :1720], pixels[:720, 1720:] = QUADS[:2]
        pixels[720:, :1720], pixels[720:, 1720:] = QUADS[2:]


def validate(rgb, pattern):
    check(rgb.shape == (66, 160, 3) and rgb.dtype == np.uint8
          and rgb.flags.c_contiguous, "unexpected output format")

    def patch(rows, columns, color):
        expected = np.array([(color >> shift) & 255 for shift in (16, 8, 0)], np.int16)
        error = int(np.max(np.abs(rgb[rows, columns] - expected)))
        check(error <= 1, f"{pattern} RGB mismatch, max channel error {error}")
        return error

    result = {}
    if pattern == "rgb_bars":
        errors = [patch(slice(None), slice(i*20+1, i*20+19), c) for i, c in enumerate(BARS)]
    elif pattern == "quadrants":
        errors = [patch(y, x, c) for (y, x), c in zip((
            (slice(0, 32), slice(0, 79)), (slice(0, 32), slice(81, 160)),
            (slice(34, 66), slice(0, 79)), (slice(34, 66), slice(81, 160))), QUADS)]
    else:
        vertical = pattern == "pillarbox_16_9"
        line = rgb[33, :, :] if vertical else rgb[:, 80, :]
        lit = np.flatnonzero(line.max(axis=1) >= 128)
        lo, hi = int(lit[0]), int(lit[-1]) + 1
        result["active_range_half_open"] = [lo, hi]
        target = (20, 140) if vertical else (8, 58)
        check(max(abs(lo - target[0]), abs(hi - target[1])) <= 1, "bar boundary mismatch")
        # HALFTONE spreads a sharp edge over two reduced pixels. Keep the
        # boundary measurements, but test flat RGB only outside that band.
        result["near_start_rgb"] = line[lo-2:lo+3].tolist()
        result["near_end_rgb"] = line[hi-3:hi+2].tolist()
        intervals = [(slice(0, lo-2), 0), (slice(hi+2, None), 0),
                     (slice(lo+2, hi-2), 0x2ac0f4 if vertical else 0xef6436)]
        errors = [patch(slice(None), r, c) if vertical else patch(r, slice(None), c)
                  for r, c in intervals]
    result["max_interior_channel_error"] = max(errors)
    return result


def summary(ns):
    ms = np.asarray(ns, np.float64) / 1e6
    p50, p95 = np.percentile(ms, [50, 95])
    return dict(samples=len(ns), p50_ms=round(float(p50), 4), p95_ms=round(float(p95), 4))


def worker(build):
    sys.path.insert(0, str(ROOT / build))
    from ambiluz import capture as cap, __version__
    source_path = ROOT / build / "ambiluz" / "capture.py"
    check(Path(cap.__file__).resolve() == source_path.resolve(), "wrong build imported")
    w, h = cap.small_size(WIDTH, HEIGHT, cap.ScreenCapture.WIDTH)
    check((w, h) == (160, 66), "unexpected reduction grid")
    dc = Source(cap)
    real_api = cap._user32
    cap._user32 = dc  # No call in _GDI can now obtain the desktop DC.
    source_hash, output_hash = hashlib.sha256(), hashlib.sha256()
    checks, durations = {}, []
    try:
        grabber = cap._GDI(("SYNTHETIC", 0, 0, WIDTH, HEIGHT, True), w, h)
        try:
            check(grabber.sdc == dc.dc and dc.opened == 1, "wrong source DC")
            for i in range(WARMUP + SAMPLES):
                pattern = PATTERNS[i % len(PATTERNS)]
                paint(dc.pixels, pattern)
                if i < len(PATTERNS):
                    source_hash.update(memoryview(dc.pixels).cast("B"))
                start = time.perf_counter_ns()
                rgb = grabber.grab()
                elapsed = time.perf_counter_ns() - start
                verified = validate(rgb, pattern)
                if pattern in checks:
                    check(checks[pattern] == verified, "non-repeatable chart")
                checks[pattern] = verified
                if i >= WARMUP:
                    durations.append(elapsed)
                    output_hash.update(memoryview(rgb).cast("B"))
        finally:
            grabber.close()
        check(dc.released == 1, "source lifetime mismatch")
    finally:
        cap._user32 = real_api
        dc.close()
    return dict(build=build, version=__version__, capture_sha256=hashlib.sha256(source_path.read_bytes()).hexdigest(),
                corpus_sha256=source_hash.hexdigest(), rgb_stream_sha256=output_hash.hexdigest(),
                checks=checks, timings_ns=durations, **summary(durations))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", choices=["baseline", "src"], help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(worker(args.worker)))
        return
    runs = []
    for build in ORDER:
        p = subprocess.run([sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()),
                            "--worker", build], cwd=ROOT, capture_output=True, encoding="utf8",
                           errors="replace", timeout=90, creationflags=subprocess.CREATE_NO_WINDOW)
        check(p.returncode == 0, p.stderr[-1200:])
        item = json.loads(p.stdout)
        runs.append(item)
        print(build, summary(item["timings_ns"]), flush=True)
    for key in ("corpus_sha256", "rgb_stream_sha256", "checks"):
        check(all(run[key] == runs[0][key] for run in runs), f"{key} differs across workers")
    totals = {}
    for build in ("baseline", "src"):
        subset = [r for r in runs if r["build"] == build]
        check(len({r["capture_sha256"] for r in subset}) == 1, "capture source changed during run")
        totals[build] = summary([t for r in subset for t in r["timings_ns"]])
    report = dict(
        scope="GDI memory DIB to _GDI.grab() return including StretchBlt, GdiFlush and contiguous uint8 RGB",
        exclusions="No screen acquisition, DXGI, LED processing, transport or display latency",
        process_order=ORDER, isolated_processes=True, desktop_pixels=False, source_dc="OBJ_MEMDC",
        input_bgrx=[WIDTH, HEIGHT, 4], output_rgb=[160, 66, 3],
        warmup_per_run=WARMUP, measured_per_run=SAMPLES, identical_rgb=True,
        patterns=PATTERNS, python=platform.python_version(), numpy=np.__version__,
        bench_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        percentiles="numpy.percentile linear, pooled measured samples by build",
        totals=totals, runs=runs)
    path = ROOT / "measurements" / "gdi-memory.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    print(json.dumps(totals), "RGB streams identical")


if __name__ == "__main__":
    main()
