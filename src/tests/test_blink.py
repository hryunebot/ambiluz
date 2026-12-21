"""Reproduce a strip incident from the same real filter path, fully offline."""
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock
import numpy as np
import pytest

from ambiluz.blink import replay_file
from ambiluz.config import Config
from ambiluz.device import SerialDevice
from ambiluz.engine import Engine
from ambiluz import outputs


@pytest.fixture
def sample(tmp_path, monkeypatch):
    monkeypatch.setattr(Engine, "_subscribe_power_events", lambda e: None)
    cfg = Config(str(tmp_path/"config.json"))
    initial = Path(__file__).with_name("synthetic-ska134.json")
    cfg.data.update(json.loads(initial.read_text(encoding="utf8")))
    cfg.set("port", "SECRET_PORT")
    cfg.set("music_device", "PRIVATE")
    e = Engine(cfg)
    e.detected_model = "SKA134"
    e.capture.state = "running"
    # Lock now stops capture immediately. Unlock must resume the fixture only.
    monkeypatch.setattr(e.capture, "start", lambda: setattr(e.capture, "state", "running"))
    dev = SerialDevice("NEVER_OPEN")
    dev.model = e.detected_model
    dev.wait_until_ready = lambda: None
    dev._write_all = lambda payload: None
    e.dev = dev

    def tick(frame, full=False, advance=True):
        e.capture.frame_count += int(advance)
        e.capture.frame = frame
        e.capture.fullscreen = full
        e._frame(e._tick_time + 1/30, 1/30)

    return e, tick, np.full((66,160,3), 61, np.uint8)


def test_replay_real_engine_and_cli(sample, tmp_path):
    e, tick, f = sample
    e.cfg.set("reverse", False)
    e.cfg.set("offset", 6)
    e.cfg.set("color_order", "GRB")
    for _ in range(162):
        tick(f)
    dark = f.copy()
    dark[:, :80] = 0
    for _ in range(5):
        tick(dark)
    for _ in range(12):
        tick(f)
    assert not list(tmp_path.glob("**/*.json"))
    path = e.save_blink()
    assert path.parent == tmp_path/"blinks"
    assert e.save_blink() != path
    text = path.read_text()
    assert not any(x in text for x in ("NEVER_OPEN", "SECRET_PORT", "PRIVATE", "config.json"))
    blob = json.loads(text)
    assert 148 <= len(blob["frames"]) <= 151
    assert 4.9 < blob["frames"][-1]["t"] <= 5
    assert len(blob["frames"][-1]["zones"]) == 93*24
    assert len(blob["frames"][-1]["output"]) == 93*6
    out = replay_file(path)
    assert out["checked"] > 100 and out["different"] == 0
    assert out["counters"]["dip_holds"] and out["largest_step"] < 5
    other = replay_file(path, "off")
    assert other["largest_step"] >= 35 and other["different"] > 0
    cmd = [sys.executable, "-B", "-m", "ambiluz", "--replay-blink", str(path), "--verify-blink"]
    check = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    assert check.returncode == 0, check.stderr
    assert json.loads(check.stdout) == out
    changed = subprocess.run(cmd + ["--protection", "off"], capture_output=True, timeout=15)
    assert changed.returncode == 1


def test_layout_and_privacy_resets(sample, monkeypatch):
    e,tick,f = sample
    with pytest.raises(ValueError):
        e.save_blink()
    for _ in range(20):
        tick(f)
    e.cfg.set("model", "SK0L27")
    tick(f)
    assert e.blink.stats()["frames"] == 1
    e.locked = True
    tick(f)
    assert e.blink.stats()["frames"] == 0
    with pytest.raises(ValueError):
        e.save_blink()
    e.locked = False
    tick(f)
    e.cfg.set("power", False)
    tick(f)
    assert not e.blink.stats()["frames"]
    e.cfg.set("power", True)
    tick(f)
    import time
    now = time.monotonic()
    monkeypatch.setattr(time, "monotonic", lambda: now+6)
    with pytest.raises(ValueError):
        e.save_blink()


@pytest.mark.parametrize("model", ["SK0127", "SK0L32", "SK0201", "SK0403"])
def test_fullscreen_focus_and_repeats(sample, model):
    e,tick,f = sample
    e.cfg.set("model", model)
    for _ in range(46):
        tick(f)
    e.capture.focus_serial += 1
    for _ in range(12):
        tick(f+30)
    tick(f*0)
    tick(f*0, advance=False)
    for _ in range(9):
        tick(f)
    boxed = f.copy()
    boxed[:, :23] = boxed[:, -23:] = 0
    for _ in range(22):
        tick(boxed, True)
    for _ in range(16):
        tick(f, True)
    out = replay_file(e.save_blink())
    assert out["different"] == 0 and out["counters"]["switches"] == 1


def test_invalid_trace(sample):
    e,tick,f = sample
    tick(f)
    path = e.save_blink()
    doc = json.loads(path.read_text())
    for bad in (None, {}, dict(doc, segments=[99999999]), dict(doc, frames=[]),
                dict(doc, settings={"port": "COM3"}), dict(doc, frames=[{"mode": 1}]),
                dict(doc, frames=doc["frames"] * 400)):
        path.write_text(json.dumps(bad))
        with pytest.raises(ValueError):
            replay_file(path)


@pytest.mark.parametrize("output", ["adalight", "wled"])
@pytest.mark.parametrize("segments", [[10,21,10,0],[4,9,4,9],[0,0,0,17],[0,0,19,0],[0,25,0,0]])
def test_controller_switch_respects_segments(sample, monkeypatch, output, segments):
    e, tick, f = sample
    original = list(e.cfg["custom_segments"])
    batches = []
    dummy = Mock(model="Memory",path="test")
    def send(data, now, allow_short):
        batches.append(data)
        return len(data)//3
    dummy.send_frame = send
    def no_auto():
        raise AssertionError("No Skydimo discovery allowed")
    monkeypatch.setattr("ambiluz.transport.list_ports", no_auto)
    op = Mock(return_value=dummy)
    monkeypatch.setattr(outputs,"open_output",op)
    e.set_output(dict(output_type=output, generic_port="COM8", wled_ip="192.168.1.4",
                      generic_segments=segments))
    assert not op.called
    for _ in range(20):
        tick(f)
    assert op.call_count == 1
    assert e.cfg["custom_segments"] == original and e.cfg["port"] == "SECRET_PORT"
    assert e.layout.n == sum(segments) and len(batches[-1]) == 3 * sum(segments)
    assert np.bincount(e.layout.side, minlength=4).tolist() == segments
    assert "192.168." not in e.save_blink().read_text()
    e.set_output({"output_type":"skydimo"})
    monkeypatch.setattr("ambiluz.transport.list_ports",lambda: [])
    e.cfg.set("port", "auto")
    tick(f)
    dummy.close.assert_called_once()
    assert e.dev is None and not e.cfg["output_type"] == "wled"


def test_apply_rejects_incomplete_outputs(sample):
    e,tick,f = sample
    for settings in [dict(output_type="wled", wled_ip="8.8.8.8",generic_segments=[2,0,3,0]),
                     dict(output_type="adalight",generic_port="auto"),
                     dict(output_type="adalight",generic_port="COM8",generic_segments=[0]*4)]:
        with pytest.raises(ValueError):
            e.set_output(settings)
    assert e.cfg["output_type"] == "skydimo" and e._pending_output is None

def test_unknown_usb_bridge_does_not_receive_led_packets(sample, monkeypatch):
    e,tick,f = sample
    e.dev = None
    e.cfg.set("port","auto")
    e.next_connect = 0
    fake = Mock()
    fake.query.return_value = (None,None)
    serial = Mock(return_value=fake)
    monkeypatch.setattr("ambiluz.transport.SerialDevice",serial)
    monkeypatch.setattr("ambiluz.transport.list_ports",lambda: [
        {"path":"COM8","likely": False}, {"path":"COM9","likely": True}])
    tick(f)
    serial.assert_called_once_with("COM9")
    fake.close.assert_called_once()
    fake.send_frame.assert_not_called()
    assert e.dev is None


def test_saved_full_preset_survives_upgrade(tmp_path):
    path = tmp_path/"settings.json"
    path.write_text('{"sync_region":"full","sync_smooth_enabled":false,"config_version":2}')
    cfg = Config(str(path))
    assert cfg["sync_region"]=="full" and not cfg["sync_smooth_enabled"]
    assert cfg["output_type"]=="skydimo" and cfg["sync_protection"]
