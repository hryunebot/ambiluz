"""Foreground and frame coherence without using any live desktop APIs."""

from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from ambiluz import capture
from ambiluz.config import Config

MON = ("mock", 0, 0, 320, 180, True)
A, B, C = 123, 456, 789


@pytest.fixture
def cap(tmp_path, monkeypatch):
    obj = capture.ScreenCapture(Config(str(tmp_path / "unwritten.json")))
    obj.cfg.set("sync_region", "auto")
    obj.cfg.set("capture_aspect", "auto")
    obj._want = True
    monkeypatch.setattr(capture, "monitors", lambda: [MON])
    monkeypatch.setattr(capture, "_user32", SimpleNamespace())
    monkeypatch.setattr(capture, "_DXGI", Mock(side_effect=AssertionError("real DXGI")))
    monkeypatch.setattr(capture, "_GDI", Mock(side_effect=AssertionError("real GDI")))
    return obj


def run_grabs(cap, monkeypatch, cases, source="monitor", backend="GDI"):
    """Each row is (opening HWND/full, closing HWND/full, fresh color or None)."""
    cap.cfg.set("capture_source", source)
    cap.cfg.set("capture_rect", [0, 0, 320, 180])
    state = SimpleNamespace(context=cases[0][0], i=0)
    snapshots, queries = [], []

    def foreground():
        queries.append(("focus", state.context[0]))
        return state.context[0]

    def bounds(window, ptr):
        assert window == state.context[0]
        queries.append(("bounds", window))
        ptr._obj.right = MON[3] if state.context[1] else 170
        ptr._obj.bottom = MON[4]
        return True

    api = SimpleNamespace(GetForegroundWindow=foreground, GetWindowRect=bounds,
                          GetShellWindow=lambda: -1, GetDesktopWindow=lambda: -2)
    monkeypatch.setattr(capture, "_user32", api)
    monkeypatch.setattr(capture, "time", SimpleNamespace(perf_counter=lambda: state.i + 1.,
                                                        sleep=lambda _duration: None))
    if source == "window":
        cap.select_window((A, 1, 2, "test"))
        monkeypatch.setattr(capture, "_client_rect", lambda _target: MON[1:5])

    class Done(BaseException):
        pass

    def grab():
        opening, closing, value = cases[state.i]
        assert state.context == opening
        queries.append(("grab", opening[0]))
        state.context = closing
        if value is not None:
            shape = (90, 160, 3) if backend == "GDI" else (180, 320, 4)
            return np.full(shape, value, np.uint8)

    device = SimpleNamespace(name=backend, small=backend == "GDI", grab=grab, close=Mock())
    cap._open = Mock(return_value=device)
    cap._wake = Mock()
    cap._wake.wait.side_effect = Done
    publish = cap._publish

    def observe(*args):
        previous = publish(*args)
        image, count, full, serial, stamp = cap.timed_snapshot()
        snapshots.append((int(image[0, 0, 0]) if image is not None else None,
                          count, full, serial, stamp))
        state.i += 1
        if state.i == len(cases):
            cap._want = False
        else:
            state.context = cases[state.i][0]
        return previous

    cap._publish = observe
    with pytest.raises(Done):
        cap._run()
    assert not cap.grab_errors
    capture._DXGI.assert_not_called()
    capture._GDI.assert_not_called()
    return snapshots, queries


@pytest.mark.parametrize("backend", ["GDI", "DXGI"])
def test_torn_switch_keeps_last_coherent_tuple_and_defers_event(cap, monkeypatch, backend):
    a, b = (A, False), (B, True)
    seq, queries = run_grabs(cap, monkeypatch, [
        (a, a, 30), (a, b, 255), (b, b, None), (b, b, 42), (b, b, 43),
    ], backend=backend)
    assert seq == [(30, 1, False, 0, 1.)] * 3 + [(42, 2, True, 1, 4.), (43, 3, True, 1, 5.)]
    assert cap.missed_frames == 2
    assert queries[5:10] == [("focus", A), ("bounds", A), ("grab", A),
                             ("focus", B), ("bounds", B)]


def test_fullscreen_change_with_same_hwnd_requires_a_new_frame(cap, monkeypatch):
    a, changed = (A, False), (A, True)
    seq, _ = run_grabs(cap, monkeypatch, [
        (a, a, 10), (a, changed, 255), (changed, changed, None), (changed, changed, 80),
    ], backend="DXGI")
    assert seq[:3] == [(10, 1, False, 0, 1.)] * 3
    assert seq[-1] == (80, 2, True, 0, 4.)


def test_rejected_bounce_back_to_same_window_is_one_pending_switch(cap, monkeypatch):
    a, b, c = (A, True), (B, False), (C, False)
    seq, _ = run_grabs(cap, monkeypatch, [
        (a, a, 12), (a, b, 211), (b, c, 212), (c, a, None),
        (a, a, None), (a, a, 44), (a, a, 45), (a, a, 46),
    ], backend="DXGI")
    assert seq[:5] == [(12, 1, True, 0, 1.)] * 5
    assert [row[3] for row in seq[5:]] == [1, 1, 1]
    assert seq[5] == (44, 2, True, 1, 6.)
    assert cap.missed_frames == 4


def test_unchanged_desktop_does_not_consume_a_pending_switch(cap, monkeypatch):
    a, b = (A, False), (B, True)
    seq, _ = run_grabs(cap, monkeypatch, [
        (a, a, 45), (b, b, None), (b, b, None), (a, a, 45),
    ], backend="DXGI")
    assert seq[:3] == [(45, 1, False, 0, 1.)] * 3
    assert seq[-1] == (45, 2, False, 1, 4.)


def test_null_focus_between_windows_cannot_publish_stale_pixels(cap, monkeypatch):
    a, b, gap = (A, False), (B, True), (None, False)
    seq, queries = run_grabs(cap, monkeypatch, [
        (a, a, 10), (a, gap, 11), (gap, gap, 12), (gap, b, 13), (b, b, 14)])
    assert seq[:4] == [(10, 1, False, 0, 1.)] * 4
    assert seq[4] == (14, 2, True, 1, 5.)
    assert ("bounds", None) not in queries
    assert len([q for q in queries if q[0] == "focus"]) == 10


def test_region_brackets_the_grab_without_reading_window_bounds(cap, monkeypatch):
    a, b = (A, False), (B, False)
    seq, queries = run_grabs(cap, monkeypatch, [
        (a, a, 20), (a, b, 255), (b, b, 90)], source="region")
    assert seq == [(20, 1, True, 0, 1.)] * 2 + [(90, 2, True, 1, 3.)]
    assert not any(q[0] == "bounds" for q in queries)


def test_selected_window_losing_foreground_must_pause(cap, monkeypatch):
    a, b = (A, False), (B, False)
    seq, _ = run_grabs(cap, monkeypatch, [(a, a, 30), (a, b, 255)], source="window")
    assert seq == [(30, 1, True, 0, 1.)]
    assert cap.state == "starting" and cap.frame is None
    assert cap.missed_frames == 1 and cap.window_target[0] == A


def test_scene_change_resets_pending_and_rejects_late_grab(cap):
    img = np.ones((10, 20, 3), np.uint8)
    size = (20, 10)
    cap._publish(0, img, size, False, B, A, 1., (A, False))
    assert cap.frame is None and cap._focus_pending
    cap.configure_source({"capture_source": "region"})
    cap._publish(0, img, size, True, A, B, 1.01, (B, True))
    cap._publish(1, img, size, True, B, None, 1.02, (B, True))
    assert cap.focus_serial == 0 and cap.frame_count == 1


def test_real_back_to_back_switches_are_not_debounced(cap):
    img = np.ones((10, 20, 3), np.uint8)
    prev = None
    for i, hwnd in enumerate((A, B, A, C)):
        prev = cap._publish(0, img, (20, 10), False, hwnd, prev,
                            1. + i * .020, (hwnd, False))
        assert cap.focus_serial == i and cap.frame_count == i+1

