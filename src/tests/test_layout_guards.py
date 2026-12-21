"""Regression tests use synthetic RGB zones and an in-memory serial sink only."""
import numpy as np
import pytest

from ambiluz.config import Config
from ambiluz.device import SerialDevice
from ambiluz.edge_monitor import EdgeMonitor
from ambiluz.engine import Engine
from ambiluz.layout import BOTTOM, LEFT, RIGHT, TOP, Layout
from ambiluz.models import MODELS


@pytest.fixture
def controller(tmp_path, monkeypatch):
    monkeypatch.setattr(Engine, "_subscribe_power_events", lambda self: None)
    monkeypatch.setattr(Engine, "_ensure_device", lambda self, now: None)
    monkeypatch.setattr(SerialDevice, "open", lambda *args: pytest.fail("no hardware"))

    def create(model, reverse=False, offset=0, segments=None):
        cfg = Config(str(tmp_path / "profile.json"))
        for key, value in dict(model=model, reverse=reverse, offset=offset,
                               sync_region="auto", sync_gamma=10, sync_smooth=10,
                               short_frames_enabled=False, brightness=100).items():
            cfg.set(key, value)
        if segments is not None:
            cfg.set("custom_segments", segments)
        engine = Engine(cfg)
        engine.capture.state = "running"
        engine._fade = 1.
        dev = SerialDevice("sim")
        dev.model = model
        dev.wait_until_ready = lambda: None
        dev._write_all = lambda packet: setattr(dev, "sent", packet)
        engine.dev = dev
        calls = 0

        def tick(img, fresh=True):
            nonlocal calls
            calls += 1
            engine.capture.frame = img
            engine.capture.frame_count += int(fresh)
            size = engine._frame(calls / 30, 1 / 30)
            assert size == engine.layout.n
            assert dev.sent[:4] == b"Ada\x00"
            assert int.from_bytes(dev.sent[4:6], "big") == size
            assert len(dev.sent) == 6 + 3 * size
            return np.frombuffer(dev.sent[6:], np.uint8).reshape(size, 3)

        return engine, tick, np.full((66, 160, 3), 80, np.uint8)

    return create


@pytest.mark.parametrize("model", sorted(MODELS))
@pytest.mark.parametrize("reverse,offset", [(False, 0), (True, 11)])
def test_every_model_filters_panel_repaints_in_screen_space(controller, model, reverse, offset):
    engine, tick, img = controller(model, reverse, offset)
    baseline = tick(img)
    layout = engine.layout
    x = layout.pos[layout.perm, 0]
    assert (x < .4).any() and (x > .6).any()
    for level, length, counter in [(0, 5, "dip_holds"), (255, 3, "white_holds")]:
        panel = img.copy()
        panel[:, :80] = level
        for _ in range(length):
            out = tick(panel)
            assert np.array_equal(out[x < .4], baseline[x < .4])
            assert np.array_equal(out[x > .6], baseline[x > .6])
        for _ in range(5):
            tick(img)
        assert engine.diag[counter] == 1
    panel[:, :80] = 0
    for _ in range(12):
        out = tick(panel)
    assert out[x < .4].max() == 0
    assert np.array_equal(out[x > .6], baseline[x > .6])


@pytest.mark.parametrize("key", ["sync_protection", "sync_smooth_enabled"])
@pytest.mark.parametrize("level", [0, 255])
def test_toggle_cancels_pending_without_stale_reuse(controller, key, level):
    engine, tick, img = controller("SK0L27", reverse=True, offset=4)
    baseline = tick(img)
    mask = engine.layout.side[engine.layout.perm] == LEFT
    panel = img.copy()
    panel[:, :80] = level
    assert np.array_equal(tick(panel)[mask], baseline[mask])
    engine.cfg.set(key, False)
    engine.capture.focus_serial += 1
    now = tick(panel, fresh=False)
    assert not np.array_equal(now[mask], baseline[mask])
    assert engine._dip_guard.key is None and engine._pending_sample is None
    assert engine._focus_state is None and engine._ramp is None
    if key == "sync_protection":
        assert engine.cfg["sync_smooth_enabled"] is True
        assert np.allclose(engine._sync_prev[engine.layout.side == LEFT], .094*80 + .906*level)
    else:
        assert np.allclose(engine._sync_prev[engine.layout.side == LEFT], level)
    tick(img)
    engine.cfg.set(key, True)
    for _ in range(6):
        baseline = tick(img)
    assert np.array_equal(tick(panel)[mask], baseline[mask])


def test_protection_off_keeps_auto_crop(controller):
    engine, tick, img = controller("SK0121")
    engine.cfg.set("sync_protection", False)
    engine.capture.fullscreen = True
    img[:, :20] = img[:, 140:] = 0
    for _ in range(12):
        tick(img)
    assert engine.active_sync_region == "movie"
    assert engine.auto_view["bounds"] == (0, 66, 20, 140)
    assert not engine.diag["dip_holds"] and not engine.diag["white_holds"]


def test_reset_prevents_layout_change_from_becoming_a_pulse(controller):
    engine, tick, img = controller("SK0127")
    engine.cfg.set("sync_protection", False)
    tick(img)
    tick(img * 0)
    engine.cfg.set("reverse", True)
    tick(img)
    assert not engine.diag["pulse"]
    assert len(engine._wire_history) == 1
    for model in ["SK0L34", "SK0201", "SK0402", "SKA134", "SK0121"]:
        engine.cfg.set("model", model)
        tick(img)
        assert len(engine._raw_edges) == len(engine._wire_history) == 1
        assert len(engine._edge_monitor.history) == 1
    assert not engine.diag["edge_events"]


def test_four_sides_and_offset_diagnostics(controller):
    engine, tick, img = controller("custom", offset=7, reverse=True, segments=[11, 23, 19, 31])
    tick(img)
    p = img.copy()
    p[-11:, :] = 0
    tick(p)
    assert engine.diag["last_dip_guard"]["bottom"] == 31
    tick(img)
    layout = engine.layout
    engine._wire_history.clear()
    engine._edge_monitor.reset()
    baseline = np.full((layout.n, 3), 54, np.uint8)
    corner = ((layout.side == RIGHT) & (layout.pos[:, 1] <= .1))[layout.perm]
    for i, level in enumerate([54, 0, 54]):
        rgb = baseline.copy()
        rgb[corner] = level
        engine._watch_wire(rgb.tobytes(), i / 30)
    assert engine.diag["upper_right_pulse"] == 1
    assert engine.diag["events"][-1]["corner"] is True
    for side, name in [(LEFT, "left"), (TOP, "upper"), (RIGHT, "right"), (BOTTOM, "bottom")]:
        engine._edge_monitor.reset()
        for i, level in enumerate([54, 0, 54]):
            rgb = baseline.copy()
            rgb[layout.side[layout.perm] == side] = level
            engine._edge_monitor.watch(rgb.tobytes(), i / 30, layout, i, "full", "test", [])
        event = engine.diag["edge_events"][-1]
        assert event["side"] == name and event["leds"] == layout.segments[side]
        assert engine.diag[name + "_events"] == 1


def test_logical_adjacency_across_physical_wrap():
    layout = Layout("perim4", [5, 7, 5, 7], offset=19)
    assert set(layout.perm[[0, -1]]) == {18, 19}
    monitor = EdgeMonitor({})
    for i, level in enumerate([1, 36, 1]):
        rgb = np.ones((layout.n, 3), np.uint8)
        rgb[[0, -1]] = level
        monitor.watch(rgb.tobytes(), i/30, layout, i, "full", "test", [])
    assert monitor.diag["bottom_events"] == 1
    assert monitor.diag["edge_events"][0]["adjacent"] is True


def test_asymmetric_bars_are_independent():
    layout = Layout("sides2", [4, 17])
    assert np.array_equal(layout.changed_fraction(layout.side == LEFT), layout.side == LEFT)
    mask = np.zeros(layout.n, bool)
    mask[3] = True
    assert not layout.neighbors(mask)[4]


@pytest.mark.parametrize("segments", [[0, 1, 0, 0], [1, 3, 2, 1], [0, 7, 0, 3], [1, 0, 10, 0]])
def test_small_custom_layout_handles_real_black_and_focus(controller, segments):
    engine, tick, img = controller("custom", reverse=True, offset=5, segments=segments)
    baseline = tick(img)
    engine.capture.focus_serial += 1
    assert np.array_equal(tick(img * 0), baseline)
    for _ in range(15):
        out = tick(img * 0)
    assert not out.any()
    assert engine.diag["switches"] == 1 and engine.diag["blackout"] == 1

@pytest.mark.parametrize("level", [61, 178])
@pytest.mark.parametrize("model", ["SKA134", "SK0L27"])
def test_split_zone_does_not_flash_at_window_boundary(controller, level, model):
    engine, tick, img = controller(model, reverse=True, offset=6)
    img.fill(level)
    base = tick(img)
    panel = img.copy()
    panel[:, :80] = 0
    for frame in [panel] * 5 + [img] * 6:
        assert np.array_equal(tick(frame), base)
    for _ in range(12):
        out = tick(panel)
    layout = engine.layout
    split = np.isclose(layout.pos[layout.perm, 0], .5)
    assert split.any()
    assert np.all(out[split] < base[split] * .65) and np.all(out[split] > 0)


def test_split_zone_only_extends_one_matching_neighbor():
    from ambiluz.desktop_dip import DesktopDipGuard
    guard = DesktopDipGuard({})
    rgb = np.full((20, 3), 100., np.float32)
    sides = np.full(20, TOP)
    guard.apply(rgb, 0., "screen", sides)
    panel = rgb.copy()
    panel[4:9] = 0
    panel[2:4] = 50
    panel[9] = (0, 50, 0)
    first = guard.apply(panel, .033, "screen", sides)
    assert np.array_equal(first[3:9], rgb[3:9])
    assert np.array_equal(first[2], panel[2])
    assert np.array_equal(first[9], panel[9])
