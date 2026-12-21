"""Offline reader checks. Only the optional integration test generates a clip."""
import io
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

import numpy as np
import pytest

from ambiluz import video_reader as vr


LEFT = (0.05, 0.2, 0.45, 0.8)
RIGHT = (0.55, 0.2, 0.95, 0.8)


def ppm(image):
    h, w = image.shape[:2]
    return f"P6\n{w} {h}\n255\n".encode() + image.tobytes()


@pytest.mark.parametrize("data", [
    b"", b"P3\n1 1\n255\n123", b"P6\n100 200\n255\nshort",
    b"P6\n999 999\n255\n", b"P6\n0 1\n255\n", b"P6\n4 4\n65535\n",
])
def test_reject_bad_stream(data):
    with pytest.raises(ValueError, match="^video_decode$"):
        vr._collect(io.BytesIO(data), None, None)


def test_medians_timing_and_preview():
    image = np.zeros((10, 20, 3), np.uint8)
    image[:, :10] = (150, 10, 20)
    image[:, 10:] = (30, 40, 230)
    image[3, 5] = 255  # bright outlier must not affect a median
    payload = ppm(np.zeros_like(image)) + ppm(image)
    preview, early = vr._collect(io.BytesIO(payload), None, None)
    assert not early
    assert preview.dtype == np.uint8 and np.array_equal(preview, image)
    ticks = []
    (t, screen, wall), early = vr._collect(io.BytesIO(payload), (LEFT, RIGHT), ticks.append)
    assert not early
    np.testing.assert_allclose(t, [0, 1/12])
    np.testing.assert_allclose(ticks, [1/12, 2/12])
    np.testing.assert_array_equal(screen, [[0, 0, 0], [150, 10, 20]])
    np.testing.assert_array_equal(wall, [[0, 0, 0], [30, 40, 230]])


@pytest.mark.parametrize("rect", [
    None, (0, 0, 0, 1), (0, 1, 1, 0), (-0.1, 0, 1, 1),
    (0, 0, 1.01, 1), (0, 0, float("nan"), 1), (0, 0, 1),
])
def test_bad_roi_before_io(rect):
    with pytest.raises(ValueError, match="^video_roi$"):
        vr.read_clip(None, LEFT, rect)


@pytest.mark.parametrize("path", [
    None, "relative.mp4", "https://example.invalid/video.mp4",
    r"\\invalid\share\clip.mov", r"\\?\C:\clip.mp4", r"C:\clip.mp4:movie.mp4",
    r"C:\CON.mp4", "bad\x00name.mp4", Path(__file__),
])
def test_no_external_input(path):
    with pytest.raises(ValueError, match="^video_file$"):
        vr.read_clip(path)


def test_input_guards_and_search(monkeypatch):
    monkeypatch.setenv("PATH", str(Path(__file__).parent))
    monkeypatch.setattr(vr, "_candidates", lambda: iter([Path(__file__)]))
    with pytest.raises(ValueError, match="^video_ffmpeg$"):
        vr._find_ffmpeg(Path(__file__).parent)
    with tempfile.TemporaryDirectory(prefix="Prism input ") as folder:
        clip = Path(folder) / "input.mp4"
        clip.touch()
        with pytest.raises(ValueError, match="^video_size$"):
            vr.read_clip(clip)
        clip.write_bytes(b"not a movie")
        with pytest.raises(ValueError, match="^video_decode$"):
            vr.read_clip(clip)
        monkeypatch.setattr(vr, "_MAX_BYTES", 1)
        with pytest.raises(ValueError, match="^video_size$"):
            vr.read_clip(clip)
        if os.name == "nt":
            assert not vr._local(Path(folder) / ".." / "clip.mp4")


def test_sandboxed_command():
    args = vr._command("ffmpeg.exe", False)
    for key, value in [("-protocol_whitelist", "fd"), ("-f", "mov"), ("-i", "fd:"),
                       ("-enable_drefs", "0"), ("-use_absolute_path", "0"),
                       ("-frames:v", "1080"), ("-t", "90")]:
        assert args[args.index(key)+1] == value
    assert "-an" in args and "-nostdin" in args and args[-1] == "pipe:1"


def test_cancellation_and_timeout(monkeypatch):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(ValueError, match="^video_cancelled$"):
        vr.read_clip(None, cancel=cancel)
    monkeypatch.setattr(vr, "_TIMEOUT", -1)
    with pytest.raises(ValueError, match="^video_timeout$"):
        vr.read_clip(None)
    killed = []
    class Stalled:
        def kill(self):
            killed.append(True)
    vr._watch(Stalled(), threading.Event(), None, time.monotonic() - 1)
    assert killed == [True]


def test_preview_after_four_seconds_of_darkness():
    black = np.zeros((32, 64, 3), dtype=np.uint8)
    countdown = black.copy()
    countdown[8:16, 32:40] = 245
    bright = np.full_like(black, 65)
    bright[:, :32] = 175
    flash = np.full_like(black, 240)
    payload = ppm(countdown)*12 + ppm(black)*4 + ppm(flash) + ppm(black) + ppm(bright)*30
    ticks = []
    image, early = vr._collect(io.BytesIO(payload), None, ticks.append)
    assert np.array_equal(image, bright)
    assert early and ticks[-1] == 5.0
    args = vr._command("ffmpeg.exe", True)
    assert args[args.index("-t")+1] == "12" and "fps=4," in args[args.index("-vf")+1]


@pytest.fixture
def local_ffmpeg(monkeypatch):
    # A trusted FFmpeg is optional for the portable package. Never search PATH.
    if os.name != "nt":
        pytest.skip("Windows FFmpeg discovery")
    monkeypatch.setenv("PATH", "")
    with tempfile.TemporaryDirectory(prefix="Prism тест ") as folder:
        try:
            ff = vr._find_ffmpeg(Path(folder))
        except ValueError:
            pytest.skip("No local WinGet or bundled FFmpeg")

        def generate(*args):
            subprocess.run(
                [str(ff), "-hide_banner", "-nostdin", "-loglevel", "error", *args],
                cwd=ff.parent, stdin=subprocess.DEVNULL, capture_output=True, check=True,
                creationflags=subprocess.CREATE_NO_WINDOW, timeout=20,
                env={"SystemRoot": os.environ["SystemRoot"]},
            )
        yield Path(folder), generate


def test_local_ffmpeg_dark_lead_in(local_ffmpeg):
    folder, generate = local_ffmpeg
    clip = folder / "countdown.mp4"
    generate("-f", "lavfi", "-i", "color=black:s=160x90:r=24:d=12", "-vf",
             "drawbox=x=0:y=0:w=80:h=90:c=gray:t=fill:enable='gte(t,4)',"
             "drawbox=x=80:y=0:w=80:h=90:c=blue:t=fill:enable='gte(t,4)'",
             "-threads", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip))
    ticks = []
    image = vr.read_clip(clip, progress=ticks.append)
    assert 4 < ticks[-1] < 6
    np.testing.assert_allclose(image[180, 140], [128, 128, 128], atol=6)
    np.testing.assert_allclose(image[180, 500], [0, 0, 255], atol=6)


def test_local_ffmpeg_phone_clip(local_ffmpeg):
    folder, generate = local_ffmpeg
    mp4 = folder / "цвета & пробел.MP4"
    mov = folder / "portrait.mov"
    # 250 ms of black followed by a red left panel and blue right panel.
    generate("-f", "lavfi", "-i", "color=black:s=160x90:r=24:d=1", "-vf",
             "drawbox=x=0:y=0:w=80:h=90:c=red:t=fill:enable='gte(t,0.25)',"
             "drawbox=x=80:y=0:w=80:h=90:c=blue:t=fill:enable='gte(t,0.25)'",
             "-threads", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(mp4))
    generate("-display_rotation", "90", "-i", str(mp4), "-c", "copy", str(mov))
    preview = vr.read_clip(mp4)
    assert preview.shape == (360, 640, 3) and preview.dtype == np.uint8
    assert preview[180, 100, 0] > 230 and preview[180, 500, 2] > 230
    ticks = []
    t, s, w = vr.read_clip(mp4, LEFT, RIGHT, progress=ticks.append)
    np.testing.assert_allclose(t, np.arange(12)/12)
    assert ticks[-1] == 1 and s.shape == w.shape == (12, 3)
    assert s[:2].max() < 10 and w[:2].max() < 10
    np.testing.assert_allclose(s[6], [255, 0, 0], atol=5)
    np.testing.assert_allclose(w[6], [0, 0, 255], atol=5)
    portrait = vr.read_clip(mov)
    assert portrait.shape == (640, 360, 3)
    t2, top, bottom = vr.read_clip(mov, (.2, .05, .8, .4), (.2, .6, .8, .95))
    np.testing.assert_allclose(t2, t)
    np.testing.assert_allclose(top[6], portrait[150, 180], atol=5)
    np.testing.assert_allclose(bottom[6], portrait[480, 180], atol=5)
    assert np.argmax(top[6]) != np.argmax(bottom[6])
    cancel = threading.Event()
    calls = []

    def stop_after_one(seconds):
        calls.append(seconds)
        cancel.set()

    with pytest.raises(ValueError, match="^video_cancelled$"):
        vr.read_clip(mov, LEFT, RIGHT, cancel=cancel, progress=stop_after_one)
    assert calls == [1/12]
