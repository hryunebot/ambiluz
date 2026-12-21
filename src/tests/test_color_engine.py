import numpy as np
import pytest

from ambiluz import calibration as cal
from ambiluz.config import Config
from ambiluz.device import SerialDevice
from ambiluz.engine import Engine
from ambiluz.blink import replay_file


@pytest.mark.parametrize("key", cal.ANCHORS)
def test_individual_adjustments(key):
    colors = np.array(list(cal.ANCHORS.values()), np.float32)
    balanced = colors * .5
    i = list(cal.ANCHORS).index(key)
    profile = cal.normalize({})
    profile[key] = [10, 20, 30]
    expected = balanced.copy()
    expected[i] += np.max(colors[i]) * np.array([.1,.2,.3])
    np.testing.assert_allclose(cal.correct(colors, balanced, cal.table(profile)), expected, atol=.001)


def test_wheel_wrap_blend_and_black():
    control = cal.table({"red":[-50,10,20], "white":[0,-20,0]})
    colors = np.array([[255,0,1],[255,1,0],[255,0,64],[0,0,0],[255,255,255]], np.float32)
    out = cal.correct(colors, colors, control)
    assert abs(out[0]-out[1]).max() <= 1.1
    assert 187 < out[2,0] < 196
    assert out[3].sum() == 0 and np.allclose(out[4], [255,204,255])
    assert out.max() <= 255 and out.min() >= 0
    np.testing.assert_array_equal(colors, cal.correct(colors, colors, None))


def test_rollback_and_separate_outputs(tmp_path, monkeypatch):
    cfg = Config(str(tmp_path/"config.json"))
    profile = cal.current_profile(cfg)
    profile["red"] = [-20, 0, 55]
    cal.save_profile(cfg, profile)
    profile["red"][0] = 100
    assert cal.current_profile(Config(cfg.path))["red"][0] == -20
    cfg.set("output_type", "wled")
    assert cal.current_profile(cfg)["red"] == [0,0,0]
    def fail():
        raise OSError("Disk full")
    monkeypatch.setattr(cfg, "save", fail)
    with pytest.raises(OSError):
        cal.save_profile(cfg, profile)
    assert cal.current_profile(cfg)["red"] == [0,0,0]


def test_preview_preserves_brightness_and_does_not_record(tmp_path, monkeypatch):
    monkeypatch.setattr(Engine, "_subscribe_power_events", lambda s: None)
    cfg = Config(str(tmp_path/"config.json"))
    cfg.set("brightness", 60)
    cfg.set("sync_gamma", 10)
    cfg.set("sync_saturation", 100)
    cfg.set("sync_smooth", 10)
    cfg.set("model", "SKA134")
    cfg.set("short_frames_enabled", False)
    profile = cal.normalize({"red":[-50,20,0]})
    e = Engine(cfg)
    assert not e.preview_color((255,0,0), profile)
    e.dev = SerialDevice("mock")
    e.dev.model = "SKA134"
    e.dev._write_all = lambda data: setattr(e.dev,"out",data[6:])
    e.dev.wait_until_ready = lambda: None
    e.capture.state = "running"
    e.capture.frame = np.full((66,160,3), (255,0,0), np.uint8)
    def advance(n):
        for _ in range(n):
            e.capture.frame_count += 1
            e._frame(e.capture.frame_count/30, 1/30)
        return np.frombuffer(e.dev.out,np.uint8).reshape(-1,3)[0].astype(int)
    old = advance(36)
    assert np.array_equal(old, [153,0,0])
    assert e.preview_color((255,0,0),profile)
    edited = advance(24)
    assert edited[0] in (76,77) and edited[1] == 31 and not edited[2]
    assert e.blink.stats()["frames"] == 0
    assert e.preview_color((0,0,0),profile)
    assert not advance(1).any()
    e.end_color_preview()
    np.testing.assert_array_equal(advance(30), old)
    cal.save_profile(cfg,profile)
    np.testing.assert_array_equal(advance(60), edited)
    assert replay_file(e.save_blink())["different"] == 0
    e.locked = True
    assert not e.preview_color((255,255,255),profile)
    assert not advance(18).any()
    assert cfg["brightness"] == 60
