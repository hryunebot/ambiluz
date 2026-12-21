"""Transport tests use a private in-memory wire, never Windows hardware."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import serial
from serial.tools import list_ports as serial_ports

from ambiluz import device, models, outputs, transport
from ambiluz.config import Config
from ambiluz.engine import Engine


class FakePort:
    def __init__(self, bus, path):
        self.bus = bus
        self.path = path
        self.closed = False
        self.rx = b""
        self.frames = []
        self.unplugged = False

    def close(self):
        self.closed = True

    def reset_input_buffer(self):
        self.rx = b""

    def reset_output_buffer(self):
        pass

    @property
    def in_waiting(self):
        return len(self.rx)

    def read(self, count):
        data, self.rx = self.rx[:count], self.rx[count:]
        return data

    def write(self, packet):
        assert not self.closed
        if self.unplugged:
            raise OSError("USB disconnected")
        if packet == b"Moni-A":
            self.bus.queries.append(self.path)
            self.rx = self.bus.answers[self.path]
            if self.bus.on_query:
                self.bus.on_query()
        else:
            self.frames.append(packet)
        return len(packet)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("No external I/O in transport tests")

    bus = SimpleNamespace(ports=[], answers={}, opened=[], queries=[], on_query=None)

    def connect(path, baud, **options):
        assert baud == 115200
        if path not in bus.answers:
            raise serial.SerialException("busy")
        port = FakePort(bus, path)
        bus.opened.append(port)
        return port

    monkeypatch.setattr(serial, "Serial", connect)
    monkeypatch.setattr(serial_ports, "comports", blocked)
    monkeypatch.setattr(transport, "list_ports", lambda: bus.ports)
    monkeypatch.setattr(outputs, "open_output", blocked)
    monkeypatch.setattr(Engine, "_subscribe_power_events", lambda self: None)
    cfg = Config(str(tmp_path / "config.json"))
    cfg.set("mode", "mono")
    cfg.set("port", "auto")
    cfg.set("model", "auto")
    cfg.set("short_frames_enabled", True)
    engine = Engine(cfg)
    monkeypatch.setattr(engine.capture, "start", blocked)
    monkeypatch.setattr(engine.audio, "start", blocked)
    return engine, bus


def candidate(path, likely=True):
    return {"path": path, "likely": likely}


@pytest.mark.parametrize("model", sorted(models.MODELS))
def test_auto_uses_reply_for_layout_and_wire_length(rig, model):
    engine, bus = rig
    bus.ports = [candidate("COM2", False), candidate("COM17")]
    bus.answers["COM17"] = model.encode() + b",\x01\x23\r\n"
    assert engine._ensure_device(1)
    expected = sum(models.MODELS[model][1])
    assert engine.detected_model == model and engine.detected_serial == "0123"
    assert engine._ensure_layout().n == expected
    engine._frame(1.1, 1/30)
    frame, = bus.opened[0].frames
    assert frame[:6] == b"Ada\x00" + expected.to_bytes(2, "big")
    assert len(frame) == expected * 3 + 6
    assert engine.diag["connects"] == 1 and not engine.diag["reconnects"]
    assert bus.queries == ["COM17"]


def test_ska132_has_95_leds_and_never_uses_ska134_prefixes(rig):
    engine, bus = rig
    bus.ports = [candidate("COM32")]
    bus.answers["COM32"] = b"ska132,serial\r\n"
    for i in range(3):
        engine._frame(1. + i/30, 1/30)
    assert engine.dev.model == "SKA132"
    assert engine.layout.segments == [25, 45, 25]
    assert engine.cfg["fps"] == 30 and engine._output_limit(95) == device.max_fps(95)
    assert engine.dev.short_frames == 0 and engine.dev.full_frames == 3
    assert all(len(p) == 291 and p[:6] == b"Ada\x00\x00\x5f" for p in bus.opened[0].frames)


@pytest.mark.parametrize("reply", [b"SK9999,unknown\r\n", b"\n", b"CH340,USB\r\n",
                                   b"SKA132\r\n", b"\x01\xff,anything\n"])
def test_bridge_or_unknown_reply_is_not_authority_to_send(rig, reply):
    engine, bus = rig
    bus.ports = [candidate("COM1", False), candidate("COM11")]
    bus.answers["COM11"] = reply
    engine._frame(2., 1/30)
    assert engine.dev is None and engine.detected_model is None
    assert bus.queries == ["COM11"]
    assert bus.opened[0].closed and bus.opened[0].frames == []
    assert not engine.diag["connects"] and not engine.diag["disconnects"]
    assert not engine._ensure_device(2.5) and bus.queries == ["COM11"]


def test_auto_continues_past_unavailable_and_unknown_bridges(rig):
    engine, bus = rig
    bus.ports = [candidate("COM4"), candidate("COM7"), candidate("COM9")]
    bus.answers.update(COM7=b"SK9999,unknown\n", COM9=b"SKA134,x\n")
    assert engine._ensure_device(1)
    assert bus.queries == ["COM7", "COM9"]
    assert bus.opened[0].closed and not bus.opened[0].frames
    assert engine.dev.path == "COM9" and engine._output_limit(93) == 60


def test_unknown_sk_device_requires_port_and_layout_and_stops_on_auto(rig):
    engine, bus = rig
    bus.ports = [candidate("COM18")]
    bus.answers["COM18"] = b"SKX999,custom\n"
    engine.cfg.set("model", "custom")
    engine.cfg.set("custom_segments", [4, 7, 4, 0])
    assert not engine._ensure_device(1)
    engine.cfg.set("port", "COM18")
    engine.cfg.set("model", "auto")
    assert not engine._ensure_device(1.1)
    engine.cfg.set("model", "custom")
    engine._frame(1.2, 1/30)
    assert engine.layout.n == 15 and engine.detected_model == "SKX999"
    approved = bus.opened[-1]
    assert len(approved.frames) == 1
    engine.cfg.set("model", "auto")
    engine._frame(1.3, 1/30)
    assert approved.closed and len(approved.frames) == 1 and engine.dev is None


def test_manual_selection_never_redirects_or_overrides_different_known_model(rig):
    engine, bus = rig
    engine.cfg.set("port", "COM8")
    engine.cfg.set("model", "SKA134")
    bus.ports = [candidate("COM9")]
    bus.answers.update(COM9=b"SKA134,x\n", COM8=b"SKA132,y\n")
    assert not engine._ensure_device(1) and not bus.queries
    bus.ports.append(candidate("COM8"))
    assert not engine._ensure_device(3)
    assert bus.queries == ["COM8"]
    assert bus.opened[0].closed and not bus.opened[0].frames


@pytest.mark.parametrize("response", [b"\n", b"not-a-strip,adapter\n"])
def test_explicit_selection_does_not_make_silent_or_unrelated_port_a_strip(rig, response):
    engine, bus = rig
    engine.cfg.set("port", "COM8")
    engine.cfg.set("model", "SKA134")
    bus.ports = [candidate("COM8", False)]
    bus.answers["COM8"] = response
    engine._frame(1, 1/30)
    assert engine.dev is None and not bus.opened[0].frames


def test_unplug_replug_at_new_port_discard_old_context(rig):
    engine, bus = rig
    bus.ports = [candidate("COM5")]
    bus.answers["COM5"] = b"SKA134,a\n"
    engine._frame(1, 1/30)
    old = bus.opened[0]
    assert engine._last_wire_context is not None
    old.unplugged = True
    bus.ports.clear()
    engine._frame(1.5, 1/30)
    assert old.closed and engine.dev is None and engine._last_wire_context is None
    assert engine.detected_model is None and engine.detected_serial is None
    assert engine.diag["disconnects"] == 1
    assert not engine._ensure_device(4.)
    bus.ports = [candidate("COM23")]
    bus.answers["COM23"] = b"SKA132,b\n"
    engine._frame(7., 1/30)
    assert engine.dev.path == "COM23" and engine.layout.n == 95
    assert len(bus.opened[-1].frames[0]) == 291
    assert engine.diag["connects"] == 2 and engine.diag["reconnects"] == 1
    assert engine.diag["last_reconnect"] and engine.diag["disconnects"] == 1


def test_sleep_does_not_probe_until_resume(rig):
    engine, bus = rig
    bus.ports = [candidate("COM7")]
    bus.answers["COM7"] = b"SKA132,abc\n"
    assert engine._ensure_device(1.)
    engine.sleeping = True
    assert not engine._ensure_device(2.) and not engine._ensure_device(20.)
    assert bus.queries == ["COM7"] and bus.opened[0].closed
    assert engine.diag["disconnects"] == 1
    bus.ports = [candidate("COM12")]
    bus.answers["COM12"] = b"SKA132,abc\n"
    engine.sleeping = False
    engine.reconnect()
    assert engine._ensure_device(20.1)
    assert bus.queries == ["COM7", "COM12"]
    assert engine.diag["reconnects"] == 1 and engine._last_wire_context is None


def test_suspend_during_handshake_closes_candidate_without_adopting(rig):
    engine, bus = rig
    bus.ports = [candidate("COM28")]
    bus.answers["COM28"] = b"SKA132,abc\n"
    bus.on_query = lambda: setattr(engine, "sleeping", True)
    assert not engine._ensure_device(1)
    assert engine.dev is None and bus.opened[0].closed and not bus.opened[0].frames
    assert not engine.diag["connects"]


@pytest.mark.parametrize("kind", ["adalight", "wled"])
def test_other_outputs_are_explicit_and_never_fall_back_to_discovery(rig, monkeypatch, kind):
    engine, bus = rig
    monkeypatch.setattr(transport, "list_ports", lambda: pytest.fail("unexpected probe"))
    proposed = [25, 45, 25, 0]
    dummy = Mock(model="adapter", path="local")
    op = Mock(side_effect=[device.DeviceError("removed"), dummy])
    monkeypatch.setattr(outputs, "open_output", op)
    engine.set_output(dict(output_type=kind, generic_port="COM3", generic_baud=115200,
                           generic_segments=proposed, wled_ip="192.168.0.25"))
    proposed[0] = 150
    assert not op.called
    assert not engine._ensure_device(1.) and not bus.queries
    assert engine._ensure_device(4.) and engine._ensure_layout().n == 95
    assert engine._output_limit(95) == (60 if kind == "wled" else 33)
    assert engine.diag["connects"] == 1 and not engine.diag["reconnects"]
    assert not bus.opened


def test_unrelated_bridge_backoff_never_hides_new_candidate(rig):
    engine, bus = rig
    bus.ports = [candidate("COM6")]
    bus.answers["COM6"] = b"OTHER,unrelated\n"
    for now in (0., 2., 4.):
        assert not engine._ensure_device(now)
    assert bus.queries == ["COM6"]
    bus.ports.append(candidate("COM15"))
    bus.answers["COM15"] = b"SKA132,yes\n"
    assert engine._ensure_device(6)
    assert bus.queries == ["COM6", "COM15"]
    assert all(not port.frames for port in bus.opened)


def test_unplug_or_manual_refresh_clears_unconfirmed_backoff(rig):
    engine, bus = rig
    bus.ports = [candidate("COM8")]
    bus.answers["COM8"] = b"SK9999,unregistered\n"
    assert not engine._ensure_device(1)
    engine.reconnect()
    assert not engine._ensure_device(1.1)
    bus.ports.clear()
    assert not engine._ensure_device(4.)
    bus.ports = [candidate("COM8")]
    bus.answers["COM8"] = b"SKA132,confirmed\n"
    assert engine._ensure_device(6.1)
    assert bus.queries == ["COM8", "COM8", "COM8"]
