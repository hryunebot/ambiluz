"""Screen-source tests use only generated RGB data and mocked Win32 responses."""

from pathlib import Path
import os
import subprocess
import sys
from unittest.mock import Mock

import numpy as np
import pytest

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ambiluz import capture
from ambiluz.capture_options import ASPECTS, CAPTURE_DEFAULTS, LABELS
from ambiluz.config import Config

ROOT = Path(__file__).resolve().parents[1]
LEFT = ("LEFT", -1920, 30, 1920, 1080, False)
MAIN = ("MAIN", 0, 0, 3440, 1440, True)
WIN = (53, 77, 14, "Mock client")
DISPLAYS = [LEFT, MAIN]


@pytest.fixture
def cap(tmp_path, monkeypatch):
    cfg = Config(str(tmp_path / "no-user-settings.json"))
    monkeypatch.setattr(capture, "monitors", lambda: DISPLAYS)
    monkeypatch.setattr(capture, "_GDI", Mock(side_effect=AssertionError("actual GDI")))
    monkeypatch.setattr(capture, "_DXGI", Mock(side_effect=AssertionError("actual DXGI")))
    return capture.ScreenCapture(cfg)


def test_pinned_monitor_survives_reordering_and_never_silently_falls_back(cap):
    assert cap._pick_monitor() == MAIN
    cap.cfg.set("capture_display", "LEFT")
    cap.cfg.set("monitor", 0)
    assert cap._pick_monitor([MAIN, LEFT]) == LEFT
    with pytest.raises(capture.TargetPaused):
        cap._pick_monitor([MAIN])
    cap.forget_screen()
    assert cap._pick_monitor() == MAIN and cap.cfg["capture_source"] == "monitor"


def test_region_origin_is_physical_and_manual_framing_is_centered(cap):
    cap.cfg.set("capture_display", "LEFT")
    cap.cfg.set("capture_source", "region")
    cap.cfg.set("capture_rect", [100, 80, 1600, 900])
    cap.cfg.set("capture_aspect", "4:3")
    assert cap._resolve(DISPLAYS) == (LEFT, (-1620, 110, 1200, 900), (-1820, 110, 1600, 900))
    assert capture.center_crop(MAIN[1:5], "16:9") == (440, 0, 2560, 1440)
    assert capture.center_crop((50, 30, 1920, 1080), "32:9") == (50, 300, 1920, 540)


@pytest.mark.parametrize("key", ASPECTS)
def test_centered_crop_is_inside_the_target(key):
    a, b = ASPECTS[key]
    for width, height in [(1920, 1080), (3440, 1440), (1080, 1920)]:
        x, y, w, h = capture.center_crop((0, 0, width, height), key)
        assert min(x, y) >= 0 and x+w <= width and y+h <= height
        assert abs(w - h*a/b) <= 2
        assert abs(x*2 + w - width) <= 1 and abs(y*2 + h - height) <= 1


@pytest.mark.parametrize("rect", [[1, 0, 1920, 50], [0, -1, 20, 20], [0, 0, 20, 0],
                                 [0, 1000, 20, 81], [0, 0, 1], ["1", 1, 2, 3], None])
def test_invalid_region_does_not_capture_a_different_display(rect):
    with pytest.raises(capture.TargetPaused):
        capture.source_rect(LEFT, rect)


def test_follow_client_and_reject_moved_window_during_grab(cap, monkeypatch):
    cap.cfg.set("capture_source", "window")
    cap.select_window(WIN)
    bounds = [-1600, 50, 960, 540]
    monkeypatch.setattr(capture, "_client_rect", lambda target: tuple(bounds))
    mon, rect, raw = cap._resolve(DISPLAYS)
    assert mon == LEFT and rect == tuple(bounds)
    frame = np.full((90, 160, 3), 31, np.uint8)
    backend = Mock(small=True)
    backend.grab.return_value = frame
    assert cap._read(backend, mon, rect, raw, "window", WIN) is frame
    assert backend.mon[1:5] == rect
    bounds[0] = 450
    with pytest.raises(capture.TargetPaused):
        cap._read(backend, mon, rect, raw, "window", WIN)
    assert cap._resolve(DISPLAYS)[0] == MAIN
    bounds[0] = -200
    with pytest.raises(capture.TargetPaused):
        cap._resolve(DISPLAYS)


def test_closed_or_reused_handle_clears_window_identity(cap, monkeypatch):
    cap.cfg.set("capture_source", "window")
    cap.select_window(WIN)
    cap._want = True
    cap.frame = np.ones((4, 4, 3), dtype=np.uint8)
    monkeypatch.setattr(capture, "_identity", lambda _h: (53, 78, 14, "Mock client"))
    with pytest.raises(capture.WindowGone) as gone:
        cap._resolve(DISPLAYS)
    cap._failed(cap._gen, gone.value)
    assert cap.window_target is None
    assert cap.sync_snapshot() == (None, 0, False, 0)
    assert cap.stats()["missed"] == 1 and cap.stats()["errors"] == 0
    with pytest.raises(capture.TargetPaused):
        cap._resolve(DISPLAYS)


def test_minimized_background_and_client_origin_are_handled_without_desktop(cap, monkeypatch):
    api = Mock()
    api.GetForegroundWindow.return_value = WIN[0]
    monkeypatch.setattr(capture, "_user32", api)
    monkeypatch.setattr(capture, "_identity", lambda _h: WIN)
    monkeypatch.setattr(capture, "_visible", lambda _h: False)
    with pytest.raises(capture.TargetPaused):
        capture._client_rect(WIN)
    api.GetClientRect.assert_not_called()
    monkeypatch.setattr(capture, "_visible", lambda _h: True)
    api.GetForegroundWindow.return_value = 42
    with pytest.raises(capture.TargetPaused):
        capture._client_rect(WIN)
    api.GetClientRect.assert_not_called()

    def client(_h, ref):
        ref._obj.right, ref._obj.bottom = 1111, 574
        return True

    def position(_h, ref):
        ref._obj.x -= 1538
        ref._obj.y += 55
        return True

    api.GetForegroundWindow.return_value = WIN[0]
    api.GetClientRect.side_effect = client
    api.ClientToScreen.side_effect = position
    assert capture._client_rect(WIN) == (-1538, 55, 1111, 574)


def test_region_sliced_before_dxgi_downscale(cap):
    tiny = ("VIRTUAL", -800, 8, 800, 400, False)
    pixels = np.zeros((400, 800, 4), np.uint8)
    pixels[50:230, 66:386] = (31, 87, 251, 255)
    backend = Mock(small=False)
    backend.grab.return_value = pixels
    rect = (-734, 58, 320, 180)
    out = cap._read(backend, tiny, rect, rect, "region", None)
    assert out.shape == (90, 160, 3)
    assert (out == [251, 87, 31]).all()
    with pytest.raises(capture.CaptureError):
        capture.crop_dxgi(pixels[:300], tiny, rect)
    assert capture.small_size(1, 16000, 160) == (8, 320)


def test_fresh_timestamp_stale_statistics_and_generation_guard(cap):
    cap._want = True
    img = np.full((90, 160, 3), 105, np.uint8)
    cap._publish(0, img, (640, 360), True, 18, None, 34.0)
    cap._publish(0, None, (640, 360), True, 18, 18, 35.0)
    assert cap.frame is img and cap.frame_count == 1 and cap.last_capture_at == 34.
    assert cap.timed_snapshot()[0] is img
    assert cap.timed_snapshot()[1:] == (1, True, 0, 34.)
    assert cap.missed_frames == 1
    cap._publish(0, img, (640, 360), False, 12, 18, 37.)
    assert cap.sync_snapshot()[1:] == (2, False, 1)
    cap._failed(0, capture.CaptureError("mock"))
    assert cap.grab_errors == 1 and cap.frame is None
    cap.stop()
    cap._publish(0, img, (640, 360), True, 22, 12, 39.)
    assert cap.frame is None and cap.frame_count == 2 and cap.last_capture_at == 0.


def test_auto_framing_only_for_automatic_mode(cap, monkeypatch):
    cap.cfg.set("sync_region", "auto")
    monkeypatch.setattr(capture, "foreground_is_fullscreen", lambda m: False)
    assert cap._auto_frame("window", MAIN) and cap._auto_frame("region", MAIN)
    assert not cap._auto_frame("monitor", MAIN)
    monkeypatch.setattr(capture, "foreground_is_fullscreen", lambda m: True)
    assert cap._auto_frame("monitor", MAIN)
    for ratio in ["native", *ASPECTS]:
        cap.cfg.set("capture_aspect", ratio)
        assert not cap._auto_frame("window", MAIN)
        assert not cap._auto_frame("monitor", MAIN)


def test_worker_generated_dxgi_region_and_no_pixels_outside(cap, monkeypatch):
    """Drive a complete worker iteration without starting a thread or reading Windows."""
    from types import SimpleNamespace
    cap.cfg.set("capture_source", "region")
    cap.cfg.set("capture_display", "LEFT")
    cap.cfg.set("capture_rect", [320, 180, 320, 180])
    cap.cfg.set("sync_region", "auto")
    cap.cfg.set("capture_aspect", "auto")
    api = SimpleNamespace(GetForegroundWindow=lambda: 27)
    monkeypatch.setattr(capture, "_user32", api)
    src = np.zeros((1080, 1920, 4), np.uint8)
    src[180:360, 320:640] = (15, 100, 76, 255)
    backend = Mock(small=False)
    backend.name = "DXGI"
    backend.grab.return_value = src
    monkeypatch.setattr(capture, "_DXGI", Mock(return_value=backend))
    cap._want = True
    first_publish = cap._publish

    def one_iteration(*args):
        previous = first_publish(*args)
        cap._want = False
        return previous

    monkeypatch.setattr(cap, "_publish", one_iteration)
    cap._wake = Mock()
    cap._wake.wait.side_effect = StopIteration
    with pytest.raises(StopIteration):
        cap._run()
    assert cap.screen_size == (320, 180) and cap.fullscreen
    assert cap.frame.shape == (90, 160, 3)
    assert (cap.frame == [76, 100, 15]).all()
    assert cap.frame_count == 1 and cap.last_capture_at > 0
    assert cap.backend_name == "DXGI" and cap.grab_errors == 0
    backend.close.assert_called_once()
    capture._GDI.assert_not_called()


def test_missing_target_never_opens_desktop(cap, monkeypatch):
    from types import SimpleNamespace
    cap.cfg.set("capture_source", "window")
    monkeypatch.setattr(capture, "_user32", SimpleNamespace())
    cap._want = True
    cap._wake = Mock()
    cap._wake.wait.side_effect = StopIteration
    with pytest.raises(StopIteration):
        cap._run()
    assert cap.frame is None and not cap.last_capture_at
    assert cap.missed_frames == 1 and cap.grab_errors == 0
    capture._DXGI.assert_not_called()
    capture._GDI.assert_not_called()


def test_switch_invalidation_guards_against_late_pixels(cap):
    cap._want = True
    frame = np.full((8, 8, 3), 40, np.uint8)
    cap._publish(0, frame, (8, 8), False, 0, None, 17.)
    cap.configure_source({"capture_source": "window", "capture_aspect": "auto"}, WIN)
    assert cap.frame is None and cap.window_target == WIN
    assert cap.cfg["sync_region"] == "auto"
    cap._publish(0, frame, (8, 8), True, 0, None, 20.)
    assert cap.frame is None and cap.last_capture_at == 0.


def test_capture_panel_offscreen():
    pytest.importorskip("PySide6")
    result = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve())],
        cwd=ROOT, env=dict(os.environ, QT_QPA_PLATFORM="offscreen"),
        capture_output=True, encoding="utf8", errors="replace", timeout=40,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _panel():
    from PySide6.QtWidgets import QApplication
    from ambiluz.capture_panel import CapturePanel
    from ambiluz import i18n

    app = QApplication([])
    assert app.platformName() == "offscreen"
    capture.monitors = Mock(return_value=DISPLAYS)
    capture._identity = Mock(return_value=WIN)
    capture.window_choices = Mock(return_value=[("Synthetic target title", WIN)])
    capture.ScreenCapture.start = Mock(side_effect=AssertionError("real capture"))
    for language in ("ru", "uk", "en"):
        i18n.set_lang(language)
        assert LABELS[language].keys() == LABELS["en"].keys()
        cfg = Config(str(ROOT / "tests/synthetic-ska134.json"))
        cfg.save = Mock(side_effect=AssertionError("settings write"))
        assert all(cfg[k] == v for k, v in CAPTURE_DEFAULTS.items())
        engine = Mock(capture=capture.ScreenCapture(cfg))
        panel = CapturePanel(cfg, engine)
        panel.show()
        app.processEvents()
        panel.source.setCurrentIndex(panel.source.findData("region"))
        panel.reload.click()
        panel.chooser.setCurrentIndex(1)
        assert panel.coordinates.isVisible()
        panel.coords[2].setValue(5555)
        panel.apply_button.click()
        engine.restart_capture.assert_not_called()
        assert cfg["capture_source"] == "monitor"
        for spin, value in zip(panel.coords, (48, 64, 1000, 640)):
            spin.setValue(value)
        panel.aspect.setCurrentIndex(panel.aspect.findData("4:3"))
        panel.apply_button.click()
        assert cfg["capture_source"] == "region" and cfg["capture_display"] == "LEFT"
        assert cfg["capture_aspect"] == "4:3" and cfg["capture_rect"] == [48,64,1000,640]
        panel.source.setCurrentIndex(panel.source.findData("window"))
        panel.apply_button.click()
        assert cfg["capture_source"] == "region"
        panel.reload.click()
        panel.chooser.setCurrentIndex(1)
        panel.aspect.setCurrentIndex(panel.aspect.findData("auto"))
        panel.apply_button.click()
        assert cfg["capture_source"] == "window" and cfg["sync_region"] == "auto"
        assert engine.capture.window_target == WIN
        assert "Synthetic target title" not in str(cfg.data)
        assert WIN[3] not in str(cfg.data)
        assert panel.chooser.count() == 1
        assert engine.restart_capture.call_count == 2
        assert panel.minimumSizeHint().width() <= 650
        cfg.save.assert_not_called()
        panel.close()
    capture.ScreenCapture.start.assert_not_called()


if __name__ == "__main__":
    _panel()
