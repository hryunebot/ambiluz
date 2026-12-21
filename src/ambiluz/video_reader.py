"""Read a local phone clip on demand, without recording, audio or network I/O."""
from __future__ import annotations

import ctypes
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import threading
import time

import numpy as np


_FPS = 12
_PREVIEW_FPS = 4
_PREVIEW_SECONDS = 12
_MAX_BYTES = 4 * 1024**3
_MAX_SECONDS = 90
_TIMEOUT = 120
_PACKAGE = "Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe"
_BUILD = re.compile(r"ffmpeg-(\d+(?:\.\d+){1,3})-(?:full|essentials)_build")


def _local(path):
    """Check the drive before any file access. Reject links in every component."""
    if not path.is_absolute() or ".." in path.parts or "\0" in str(path):
        return False
    if os.name == "nt":
        if not re.fullmatch(r"[A-Za-z]:", path.drive):
            return False  # UNC, devices and extended path syntax
        if any(":" in p or p.endswith((" ", ".")) or Path(p).is_reserved()
               for p in path.parts[1:]):
            return False
        kernel = ctypes.windll.kernel32
        if kernel.GetDriveTypeW(ctypes.c_wchar_p(path.anchor)) not in (2, 3):
            return False  # removable or fixed local storage only
        for part in [*reversed(path.parents), path]:
            attrs = kernel.GetFileAttributesW(ctypes.c_wchar_p(str(part)))
            if attrs == -1 or attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                return False
    elif any(p.is_symlink() for p in (*path.parents, path)):
        return False
    return True


def _candidates():
    # No PATH search, cwd-relative tools, file associations or shell commands.
    if os.name != "nt":
        return
    package = Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Packages" / _PACKAGE
    if _local(package):
        builds = []
        for entry in package.iterdir():
            match = _BUILD.fullmatch(entry.name)
            if match:
                builds.append((tuple(map(int, match[1].split("."))), entry))
        for _, build in sorted(builds, reverse=True):
            yield build / "bin" / "ffmpeg.exe"
    root = Path(__file__).parents[2]
    yield root / "runtime" / "ffmpeg" / "bin" / "ffmpeg.exe"


def _find_ffmpeg(video_dir):
    try:
        for exe in _candidates():
            if not _local(exe) or not exe.is_file():
                continue
            # samefile also handles alternate case and short Windows names.
            if exe.parent.samefile(video_dir) or exe.parent.samefile(Path.cwd()):
                continue
            return exe
    except (OSError, RuntimeError, ValueError):
        pass
    raise ValueError("video_ffmpeg")


def _open_source(path):
    try:
        path = Path(path)
        if path.suffix.lower() not in {".mp4", ".mov"} or not _local(path):
            raise ValueError
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError
        stream = path.open("rb", buffering=0)
    except (OSError, TypeError, ValueError):
        raise ValueError("video_file") from None
    try:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(info, opened):
            raise ValueError("video_file")
        if not 0 < opened.st_size <= _MAX_BYTES:
            raise ValueError("video_size")
        if stream.read(8)[4:] not in (b"ftyp", b"moov", b"wide", b"mdat", b"free", b"skip"):
            raise ValueError("video_decode")
        stream.seek(0)
        return path, stream
    except BaseException:
        stream.close()
        raise


def _rect(rect):
    try:
        x0, y0, x1, y1 = map(float, rect)
        if 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1:
            return x0, y0, x1, y1
    except (TypeError, ValueError, OverflowError):
        pass
    raise ValueError("video_roi")


def _command(exe, preview):
    seconds = _PREVIEW_SECONDS if preview else _MAX_SECONDS
    fps = _PREVIEW_FPS if preview else _FPS
    side = 640 if preview else 384
    # fd: uses the seekable, already-open stdin file. Only fd is permitted
    # on input. MOV external data references are disabled independently.
    return [
        str(exe), "-hide_banner", "-nostdin", "-loglevel", "error", "-xerror",
        "-max_alloc", "268435456", "-max_pixels", "16777216",
        "-threads", "2", "-filter_threads", "1", "-protocol_whitelist", "fd",
        "-f", "mov", "-enable_drefs", "0", "-use_absolute_path", "0", "-i", "fd:",
        "-map", "0:V:0", "-an", "-sn", "-dn", "-t", str(seconds),
        "-frames:v", str(seconds * fps),
        "-vf", (f"setpts=PTS-STARTPTS,fps={fps},scale={side}:{side}:flags=area:"
                "force_original_aspect_ratio=decrease:reset_sar=1"),
        "-c:v", "ppm", "-threads", "1", "-pix_fmt", "rgb24", "-f", "image2pipe", "pipe:1",
    ]


def _frame(pipe):
    # FFmpeg P6 carries dimensions after display rotation. Bound both header
    # and payload before allocating any array, even on truncated output.
    magic = pipe.readline(4)
    if not magic:
        return None
    dims = re.fullmatch(rb"([0-9]{1,3}) ([0-9]{1,3})\n", pipe.readline(12))
    if magic != b"P6\n" or not dims or pipe.readline(5) != b"255\n":
        raise ValueError("video_decode")
    width, height = map(int, dims.groups())
    if not (0 < width <= 640 and 0 < height <= 640):
        raise ValueError("video_decode")
    size = width * height * 3
    pixels = pipe.read(size)
    if len(pixels) != size:
        raise ValueError("video_decode")
    return np.frombuffer(pixels, np.uint8).reshape(height, width, 3)


def _median(image, rect):
    h, w = image.shape[:2]
    x0, y0, x1, y1 = rect
    area = image[int(y0*h):math.ceil(y1*h), int(x0*w):math.ceil(x1*w)]
    return np.median(area, axis=(0, 1))


def _collect(pipe, regions, progress, cancel=None):
    best = None
    best_score = -1.0
    samples = []
    fps = _FPS if regions else _PREVIEW_FPS
    seconds = _MAX_SECONDS if regions else _PREVIEW_SECONDS
    bright_run = 0
    for i in range(seconds * fps):
        if cancel is not None and cancel.is_set():
            raise ValueError("video_cancelled")
        image = _frame(pipe)
        if image is None:
            break
        if regions:
            samples.append([_median(image, r) for r in regions])
        else:
            # Ignore a black lead-in and prefer visible detail over white flashes.
            small = image[::8, ::8]
            light = small.max(axis=2)
            clipped = (small.min(axis=2) > 250).mean()
            mean = light.mean()
            score = min(180, mean) + 0.5 * light.std() - 70 * clipped
            # Small countdown letters and isolated flashes do not qualify.
            lit = mean >= 52 and (light >= 90).mean() >= 0.14 and clipped < 0.75
            bright_run = bright_run + 1 if lit else 0
            if score > best_score:
                best, best_score = image.copy(), score
        if progress is not None:
            progress((i + 1) / fps)
        # PatternWindow begins with 3 s of countdown followed by a black patch.
        # Keep a fallback for short or dim recordings, but prefer a lit plateau.
        if bright_run >= 2 and i + 1 >= 4 * fps:
            return image.copy(), True
    if best is not None:
        return best, False
    if not samples:
        raise ValueError("video_decode")
    rgb = np.asarray(samples, dtype=np.float32)
    result = np.arange(len(rgb), dtype=np.float64) / _FPS, rgb[:, 0], rgb[:, 1]
    return result, False


def _check(cancel, deadline):
    if cancel is not None and cancel.is_set():
        raise ValueError("video_cancelled")
    if time.monotonic() >= deadline:
        raise ValueError("video_timeout")


def _watch(proc, done, cancel, deadline):
    # A blocked pipe read must be interruptible even if the decoder is stalled.
    while not done.wait(0.05):
        if time.monotonic() >= deadline or (cancel is not None and cancel.is_set()):
            try:
                proc.kill()
            except OSError:
                pass
            return


def read_clip(path, screen=None, wall=None, *, cancel=None, progress=None):
    """Read an absolute local MP4/MOV path. A no-ROI call returns RGB uint8 HxWx3.

    The preview searches up to 12 seconds at 4 Hz for a lit scene.
    Two normalized (left, top, right, bottom) boxes refer to that rotated preview.
    Return (seconds, screen_rgb, wall_rgb) at 12 Hz, starting at zero, up to 90 s.
    Progress is decoded seconds. Invoke on a worker with an optional threading.Event.
    """
    regions = None if screen is None and wall is None else (_rect(screen), _rect(wall))
    deadline = time.monotonic() + (min(20, _TIMEOUT) if regions is None else _TIMEOUT)
    _check(cancel, deadline)
    try:
        path, source = _open_source(path)
        with source:
            exe = _find_ffmpeg(path.parent)
            try:
                proc = subprocess.Popen(
                    _command(exe, regions is None), stdin=source, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, cwd=exe.parent, shell=False,
                    env={"SystemRoot": os.environ.get("SystemRoot", r"C:\Windows")},
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except OSError:
                raise ValueError("video_ffmpeg") from None
            with proc:
                done = threading.Event()
                worker = threading.Thread(target=_watch, args=(proc, done, cancel, deadline), daemon=True)
                try:
                    worker.start()
                    result, early = _collect(proc.stdout, regions, progress, cancel)
                    # On early success the pipe can still be full. Kill the child
                    # in finally before Popen.__exit__ waits for it.
                    if not early and proc.wait() != 0:
                        raise ValueError("video_decode")
                    return result
                finally:
                    done.set()
                    if proc.poll() is None:
                        proc.kill()
                    if worker.ident is not None:
                        worker.join()
                    _check(cancel, deadline)
    except OSError:
        raise ValueError("video_decode") from None
