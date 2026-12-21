"""Windows backends that can be tested without the LED strip."""
import numpy as np


def test_ska134_short_frames_accumulate_from_last_sent_values():
    from ambiluz.device import FULL_REFRESH_SECONDS, SerialDevice

    device = SerialDevice("COM5")
    device.model = "SKA134"
    sent = []
    device._write_all = sent.append
    blue = bytes([0, 0, 80]) * 93
    prefix_red = bytes([80, 0, 0]) * 20 + blue[20 * 3:]
    almost = prefix_red[:-1] + bytes([82])
    changed_tail = almost[:-1] + bytes([83])
    assert device.send_frame(blue, 0.0, allow_short=True) == 93
    assert device.send_frame(almost, 0.1, allow_short=True) == 20
    assert sent[-1] == b"Ada\x00\x00\x14" + prefix_red[:20 * 3]
    assert device.send_frame(almost, 0.15, allow_short=True) == 0
    assert len(sent) == 2
    assert device.send_frame(changed_tail, 0.2, allow_short=True) == 93
    assert device.send_frame(changed_tail[:-1] + bytes([84]), 0.21, allow_short=True) == 93
    assert device.send_frame(changed_tail[:-1] + bytes([84]), 0.22, allow_short=True) == 0
    assert device.send_frame(changed_tail, 0.21 + FULL_REFRESH_SECONDS + 0.01, allow_short=True) == 93
    device.close()
    assert device.send_frame(changed_tail, 1.0, allow_short=True) == 93
    device.model = "SK0134"
    assert device.send_frame(changed_tail, 1.1, allow_short=True) == 93
    assert (device.full_frames, device.short_frames) == (6, 1)


def test_ska134_waits_for_each_previous_packet_to_clear_the_wire(monkeypatch):
    from ambiluz import device as transport

    clock = [0.0]
    writes = []
    monkeypatch.setattr(transport.time, "perf_counter", lambda: clock[0])
    monkeypatch.setattr(transport.time, "sleep", lambda delay: clock.__setitem__(0, clock[0] + delay))
    device = transport.SerialDevice("COM5")
    device.model = "SKA134"

    def write(packet):
        writes.append((clock[0], len(packet)))
        clock[0] += 0.020

    device._write_all = write
    blue = bytes([0, 0, 80]) * 93
    prefix_red = bytes([80, 0, 0]) * 20 + blue[20 * 3:]
    device.send_frame(blue, 0.0, allow_short=True)
    device.send_frame(prefix_red, 0.1, allow_short=True)
    device.send_frame(blue, 0.2, allow_short=True)
    assert [length for _, length in writes] == [285, 66, 66]
    for (start, size), (next_start, _) in zip(writes, writes[1:]):
        assert next_start - start >= size / 11520
    assert writes[1][0] - writes[0][0] < 0.030


def test_video_left_edge_refreshes_and_screen_changes_force_full_packets():
    from ambiluz.config import Config
    from ambiluz.device import SerialDevice
    from ambiluz.engine import Engine

    cfg = Config()
    cfg.set("model", "SKA134")
    cfg.set("short_frames_enabled", True)  # opt in, regardless of the shipped full-frame profile
    cfg.set("reverse", True)
    cfg.set("sync_region", "movie")
    engine = Engine(cfg)
    engine.dev = SerialDevice("COM5")
    engine.dev.model = "SKA134"
    packets = []
    engine.dev._write_all = packets.append
    engine.capture.state = "running"
    colors = np.full((93, 3), [32, 70, 120], dtype=np.float32)
    engine._sync = lambda *_: colors

    assert engine._frame(1.0, 0.5) == 93
    colors[-20:] = (180, 40, 30)
    assert engine._frame(1.05, 0.05) == 20
    colors[:2] = (15, 180, 25)
    assert engine._frame(1.10, 0.05) == 93
    assert packets[-1][-3:] != packets[0][-3:]  # Physical tail is the left edge.
    assert engine._frame(1.15, 0.05) == 0
    cfg.select_sync_region("full")
    assert engine._frame(1.20, 0.05) == 93
    engine._unlock_generation += 1
    assert engine._frame(1.25, 0.05) == 93
    cfg.set("offset", 1)
    assert engine._frame(1.30, 0.05) == 93


def test_side_bars_with_full_width_playback_controls():
    from ambiluz.engine import BorderDetector

    frame = np.zeros((66, 160, 3), dtype=np.uint8)
    frame[:, 20:140] = (230, 188, 156)
    frame[-3:] = 255
    detector = BorderDetector()
    for _ in range(12):
        bounds = detector.update(frame)
    assert bounds == (0, 66, 20, 140)


def test_sync_white_balance_corrects_gray_and_warm_colors_and_dims_blue():
    from ambiluz.engine import sync_white_balance

    colors = np.array([[32, 32, 32], [230, 188, 156], [42, 105, 215]], dtype=np.float32)
    gains = np.array([1.00, 0.82, 0.35], dtype=np.float32)
    np.testing.assert_allclose(
        sync_white_balance(colors, gains),
        [[32 * 2 / 3, 26.24 * 2 / 3, 11.2 * 2 / 3], [230, 103.4, 39], [29.4, 120.05, 150.5]],
    )


def test_sync_white_balance_reduces_violet_brightness_and_excess_blue():
    from ambiluz.engine import sync_white_balance

    colors = np.array([[160, 60, 220], [145, 210, 170]], dtype=np.float32)
    result = sync_white_balance(colors, np.ones(3, dtype=np.float32))
    np.testing.assert_allclose(result, [[104, 39, 75.075], [145, 210, 64.6]])


def test_sync_white_balance_preserves_yellow_mix_and_black():
    from ambiluz.engine import sync_white_balance

    colors = np.array([[0, 0, 0], [212, 207, 54], [0, 0, 224]], dtype=np.float32)
    black, yellow, blue = sync_white_balance(colors, np.ones(3, dtype=np.float32))
    np.testing.assert_array_equal(black, [0, 0, 0])
    assert yellow[0] == 212 and yellow[1] > 190 and yellow[2] < 20
    np.testing.assert_allclose(blue, [0, 156.8 * 0.10 * 0.08 / 0.15, 156.8])


def test_movie_samples_a_wide_band_inside_the_video():
    from ambiluz.config import Config
    from ambiluz.engine import Engine
    from ambiluz.layout import Layout

    config = Config()
    config.set("sync_region", "movie")
    config.set("sync_depth", 18)
    config.set("sync_gamma", 10)
    config.set("sync_saturation", 100)
    config.set("sync_smooth_enabled", False)
    engine = Engine(config)
    frame = np.zeros((100, 200, 3), dtype=np.uint8)
    frame[:, 20:180] = (30, 70, 200)
    frame[4:12, 26:174] = (220, 140, 80)
    frame[12:21, 26:174] = (180, 100, 40)
    engine.capture.frame = frame
    for _ in range(12):
        colors = engine._sync(Layout("strip", [4]), 1 / 30)
    assert engine.border_crop == (4, 96, 26, 174, 100, 200)
    expected = (8 * np.array([220, 140, 80]) + 8.56 * np.array([180, 100, 40])) / 16.56
    np.testing.assert_allclose(colors, [expected] * 4, rtol=1e-6)


def test_full_and_movie_sample_exact_pixel_coverage_on_all_four_sides():
    from ambiluz.config import Config
    from ambiluz.engine import Engine
    from ambiluz.layout import Layout

    height, width, bar = 66, 160, 22
    frame = np.zeros((height, width, 3), dtype=np.uint8)
    rng = np.random.default_rng(42)
    frame[:, bar:-bar] = rng.integers(40, 256, size=(height, width - 2 * bar, 3), dtype=np.uint8)
    layout = Layout("perim4", [21, 51, 21, 51])
    xs, ys = np.arange(width), np.arange(height)

    for region in ("full", "movie"):
        cfg = Config()
        for key, value in (("sync_region", region), ("sync_blackborder", False),
                           ("sync_depth", 12), ("sync_gamma", 10), ("sync_saturation", 100),
                           ("sync_minlevel", 0), ("sync_smooth_enabled", False)):
            cfg.set(key, value)
        engine = Engine(cfg)
        engine.capture.frame = frame
        for _ in range(12):
            actual = engine._sync(layout, 1 / 30)

        left, top, right, bottom = 0, 0, width, height
        if region == "movie":
            inset_x, inset_y = (width - 2 * bar) * 0.04, height * 0.04
            left, top, right, bottom = bar + inset_x, inset_y, width - bar - inset_x, height - inset_y
        expected = []
        for x0, y0, x1, y1 in layout.rects(0.12).astype(np.float64):
            x0, x1 = left + x0 * (right - left), left + x1 * (right - left)
            y0, y1 = top + y0 * (bottom - top), top + y1 * (bottom - top)
            wx = np.maximum(0, np.minimum(xs + 1, x1) - np.maximum(xs, x0))
            wy = np.maximum(0, np.minimum(ys + 1, y1) - np.maximum(ys, y0))
            weights = wy[:, None] * wx
            expected.append(np.einsum("ij,ijc->c", weights, frame) / weights.sum())
        np.testing.assert_allclose(actual, expected, atol=1e-4, rtol=0)


def test_auto_sync_switches_only_for_fullscreen_video_with_bars():
    from ambiluz.config import Config
    from ambiluz.engine import Engine
    from ambiluz.layout import Layout

    cfg = Config()
    cfg.select_sync_region("auto")
    engine = Engine(cfg)
    layout = Layout("perim3", [2, 4, 2])
    video = np.zeros((66, 160, 3), dtype=np.uint8)
    video[:, 20:140] = (180, 100, 40)
    engine.capture.frame = video

    for _ in range(12):
        engine._sync(layout, 1 / 34)
    assert engine.active_sync_region == "full"
    assert engine.border_crop == (0, 66, 0, 160, 66, 160)

    engine.capture.fullscreen = True
    for _ in range(12):
        engine._sync(layout, 1 / 34)
    assert engine.active_sync_region == "movie"
    assert engine.border_crop == (3, 63, 25, 135, 66, 160)

    engine.capture.frame = np.full_like(video, 150)
    for _ in range(12):
        engine._sync(layout, 1 / 34)
    assert engine.active_sync_region == "full"

    engine.capture.frame = video
    for _ in range(12):
        engine._sync(layout, 1 / 34)
    assert engine.active_sync_region == "movie"
    engine.capture.fullscreen = False
    engine._sync(layout, 1 / 34)
    assert engine.active_sync_region == "full"


def test_movie_transition_gently_lights_the_sides(monkeypatch):
    from ambiluz.config import Config
    from ambiluz.engine import Engine
    from ambiluz.layout import LEFT, RIGHT

    monkeypatch.setattr(Engine, "_subscribe_power_events", lambda self: None)
    monkeypatch.setattr(Engine, "_ensure_device", lambda self, now: None)
    for start_region in ("full", "auto"):
        cfg = Config()
        cfg.select_sync_region(start_region)
        cfg.set("mode", "sync")
        cfg.set("power", True)
        cfg.set("model", "custom")
        cfg.set("custom_segments", [2, 4, 2, 0])
        cfg.set("brightness", 100)
        cfg.set("sync_depth", 12)
        cfg.set("sync_gamma", 10)
        cfg.set("sync_saturation", 100)
        cfg.set("sync_smooth_enabled", False)

        engine = Engine(cfg)
        engine.capture.state = "running"
        video = np.zeros((66, 160, 3), dtype=np.uint8)
        engine.capture.frame = video
        for tick in range(15):
            engine._frame(tick / 30, 1 / 30)

        video[:, 20:140, 0] = 200
        if start_region == "auto":
            engine.capture.fullscreen = True
        else:
            cfg.select_sync_region("movie")

        sides = np.isin(engine.layout.side, (LEFT, RIGHT))
        red = []
        for tick in range(15, 15 + 40):
            engine._frame(tick / 30, 1 / 30)
            red.append(engine.preview_colors[sides, 0].copy())

        assert engine.active_sync_region == "movie"
        assert np.all(red[11] - red[10] <= 3)
        assert np.all((80 < red[24]) & (red[24] < 120))
        assert np.all(np.diff(red, axis=0) >= -1e-4)
        np.testing.assert_allclose(red[-1], 200)


def test_screen_presets_leave_color_calibration_untouched():
    from ambiluz.__main__ import apply_commands, commands_from, parse_args
    from ambiluz.config import Config

    cfg = Config()
    cfg.set("mode", "mono")
    cfg.set("wb_b", 25)
    cfg.set("sync_depth", 18)
    for region, crop in (("movie", True), ("full", False), ("auto", False)):
        apply_commands(cfg, commands_from(parse_args(["--sync-region", region])))
        assert cfg["mode"] == "sync" and cfg["sync_region"] == region
        assert cfg["sync_blackborder"] is crop
        assert cfg["wb_b"] == 25 and cfg["sync_depth"] == 18


def test_downscale_any_resolution():
    from ambiluz.capture import downscale, small_size
    for w, h in [(1920, 1080), (2560, 1440), (3840, 2160), (3440, 1440), (1366, 768), (1080, 1920)]:
        W, H = small_size(w, h, 160)
        img = np.zeros((h, w, 4), np.uint8)
        img[:, : w // 2] = (255, 0, 0, 255)          # BGRA: left half blue
        img[:, w // 2:] = (0, 0, 255, 255)           # right half red
        out = downscale(img, W, H)
        assert out.shape == (H, W, 3) and out.dtype == np.uint8 and W == 160
        assert tuple(out[H // 2, 2]) == (0, 0, 255)   # RGB: blue on the left
        assert tuple(out[H // 2, -3]) == (255, 0, 0)  # red on the right


def test_monitors_and_ports_shape():
    from ambiluz.capture import monitors
    from ambiluz.device import list_ports
    for m in monitors():
        assert len(m) == 6 and m[3] > 0 and m[4] > 0
    for p in list_ports():
        assert set(p) == {"path", "vid", "pid", "likely"} and p["path"].upper().startswith("COM")


def test_config_portable_even_if_legacy_path_set(monkeypatch):  # noqa: D103
    import importlib
    monkeypatch.setenv("AMBILUZ_CONFIG_DIR", r"C:\fake\installed")
    monkeypatch.setenv("APPDATA", r"C:\fake\Roaming")
    from ambiluz import config
    importlib.reload(config)
    try:
        from pathlib import Path
        assert Path(config.CONFIG_PATH) == Path(config.__file__).resolve().parents[1]/"profile"/"config.json"
    finally:
        monkeypatch.undo()
        importlib.reload(config)
