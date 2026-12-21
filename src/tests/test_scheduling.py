"""Offline tests at the packet boundary. No opened screen, port, or profile."""
from pathlib import Path
import numpy as np
import pytest
from ambiluz.engine import Engine
from ambiluz.device import SerialDevice
from ambiluz.config import Config


@pytest.fixture
def rig(monkeypatch):
    cfg = Config(str(Path(__file__).parent / "synthetic-ska134.json"))
    monkeypatch.setattr(Engine, "_subscribe_power_events", lambda self: None)
    monkeypatch.setattr(Engine, "_ensure_device", lambda self, now: True)
    e = Engine(cfg)
    e.detected_model = "SKA134"
    e.dev = SerialDevice("sim")
    e.dev.model = "SKA134"
    e.dev.wait_until_ready = lambda: None
    e.dev._write_all = lambda data: setattr(e.dev, "packet", data)
    e.capture.state = "running"
    e._fade = 1.
    now = 1.
    def step(img, dt=1/30, fresh=True):
        nonlocal now
        now += dt
        e.capture.frame = img
        e.capture.frame_count += int(fresh)
        assert e._frame(now, dt) == 93
        assert len(e.dev.packet) == 285
        return np.frombuffer(e.dev.packet[6:], np.uint8).reshape(-1, 3).astype(int)
    frame = np.full((66,160,3), 200, np.uint8)
    step(frame)
    return e, step, frame


@pytest.mark.parametrize("fps", [30,60])
@pytest.mark.parametrize("length", [.157,.300,.311])
def test_return_window_in_elapsed_time(rig, fps, length):
    e, _, _ = rig
    e._wire_history.clear()
    e._before_history.clear()
    a = np.full((93,3), 200, np.uint8)
    b = a.copy()
    b[72:90] = 40
    n = int(np.ceil(fps*length))
    for t, x in [(-1/fps,a)] + [(i*length/n,b) for i in range(n)] + [(length,a),(length+.01,a)]:
        e._watch_wire(x.tobytes(), t, before=True, actual=x.tobytes())
        e._watch_wire(x.tobytes(), t)
    assert e.diag["pulse"] == e.diag["before_pulse"] == int(length < .310)
    if length < .310:
        assert e.diag["last_pulse_leds"] == 18
        assert e.diag["last_before_output_delta"] == 160


def test_stable_ignores_prefix_flag_even_for_static_scene(rig):
    e, step, frame = rig
    e.cfg.set("short_frames_enabled", True)
    for _ in range(20):
        step(frame)
    assert not e.short_packets_permitted()
    assert e.dev.full_frames == 21 and e.dev.short_frames == 0
    e.cfg.set("sync_region", "movie")
    assert e.short_packets_permitted()


@pytest.mark.parametrize("level", [0,40,60])
def test_two_slow_ticks_and_a_repaint(rig, level):
    e, step, img = rig
    base = step(img, .090)
    e.capture.focus_serial += 1
    low = img.copy()
    low[:57,:80] = level
    out = [step(low, .090)] + [step(low) for _ in range(4)] + [step(img) for _ in range(5)]
    assert e.diag["late_checks"] == 2 and e.diag["late_pairs"] == 1
    assert e.diag["switches"] == 1
    assert abs(np.stack(out)[:,72:90] - base[72:90]).max() < 24
    # Rounding of 200 × .87 × .25 straddles the half-byte value 43.5.
    assert abs(out[-1] - base).max() <= 1
    assert np.array_equal(out[-1][:21], base[:21])


def test_repeat_is_not_confirmation_but_static_dxgi_expires(rig):
    e, step, img = rig
    base = step(img)
    low = img.copy()
    low[18:51,:20] = 40
    assert np.array_equal(step(low), base)
    for _ in range(5):
        assert np.array_equal(step(low, fresh=False), base)
    assert e.diag["pending_expired"] == 0
    end = step(low, fresh=False)
    assert e.diag["pending_expired"] == 1
    assert end[83,0] < base[83,0] - 100
    for _ in range(6):
        end = step(low, fresh=False)
    assert end[83,0] < 35
