"""Offline packet tests. No physical COM or network socket is ever used."""

import struct
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ambiluz import outputs
from ambiluz.device import DeviceError

SERIAL = dict(output_type="adalight", generic_port="COM7", generic_baud=115200)
WLED = dict(output_type="wled", wled_ip="192.168.2.31")


@pytest.fixture(autouse=True)
def transports(monkeypatch):
    import serial

    usb = Mock()
    usb.write.side_effect = len
    udp = Mock()
    udp.sendto.side_effect = lambda packet, target: len(packet)
    serial_factory = Mock(return_value=usb)
    socket_factory = Mock(return_value=udp)
    monkeypatch.setattr(serial, "Serial", serial_factory)
    monkeypatch.setattr(outputs, "socket", SimpleNamespace(
        socket=socket_factory, AF_INET=2, SOCK_DGRAM=2))
    fake_time = SimpleNamespace(monotonic=lambda: 12., perf_counter=lambda: 12., sleep=Mock())
    monkeypatch.setattr(outputs, "time", fake_time)
    return SimpleNamespace(usb=usb, udp=udp, serial=serial_factory,
                           socket=socket_factory, clock=fake_time)


@pytest.mark.parametrize("settings", [
    {}, None, {"output_type": "skydimo"}, {"output_type": "automatic"},
    {"output_type": "wled"}, {"output_type": "adalight"},
    *[dict(SERIAL, generic_port=x) for x in
      (None, "auto", "", "COM", "COM0", "COM0001", "COM12345", "COM7:", "COM7/foo",
       "COM７", "socket://localhost", r"\\.\COM1", 2)],
    *[dict(SERIAL, generic_baud=x) for x in
      (None, True, 9600, "115200", 115200.0, -1, 9999999)],
    *[dict(WLED, wled_ip=x) for x in
      (None, "", "127.0.0.1", "0.0.0.0", "192.168.1.255", "192.168.0.0",
       "172.15.0.8", "172.32.0.8", "192.169.0.8", "169.254.18.2",
       "100.64.0.1", "224.1.1.2", "255.255.255.255", "8.8.8.8", "foo.local",
       "192.168.1.7:4048", "10.0.0.2/8", "http://192.168.0.7", "10.0.0.256",
       "10.1.02.3", "10.1", 167772161, "fe80::1", "::ffff:192.168.0.1")],
])
def test_invalid_setting_never_opens_anything(transports, settings):
    for action in (outputs.validate_output, outputs.open_output):
        with pytest.raises(ValueError):
            action(settings)
    transports.serial.assert_not_called()
    transports.socket.assert_not_called()


@pytest.mark.parametrize("ip", ["10.0.0.1", "172.16.0.8", "172.31.255.254",
                               "192.168.23.21"])
def test_valid_lan_addresses_and_dry_validation(transports, ip):
    cfg = dict(WLED, wled_ip=ip)
    outputs.validate_output(cfg)
    assert outputs.output_limit(cfg, 1200) == 60
    transports.socket.assert_not_called()
    transports.serial.assert_not_called()


@pytest.mark.parametrize("baud", outputs.BAUD_RATES)
def test_only_selected_serial_port_is_opened(transports, baud):
    cfg = dict(SERIAL, generic_port=" com12 ", generic_baud=baud)
    outputs.validate_output(cfg)
    transports.serial.assert_not_called()
    device = outputs.open_output(cfg)
    assert device.path == "COM12" and device.model == "Adalight"
    transports.serial.assert_called_once_with("COM12", baud, bytesize=8,
                                              parity="N", stopbits=1,
                                              timeout=0, write_timeout=0.5)
    transports.usb.write.assert_not_called()
    transports.usb.read.assert_not_called()
    transports.socket.assert_not_called()


@pytest.mark.parametrize("count,header", [
    (1, b"Ada\x00\x00\x55"), (93, b"Ada\x00\x5c\x09"),
    (256, b"Ada\x00\xff\xaa"), (257, b"Ada\x01\x00\x54"),
    (1200, b"Ada\x04\xaf\xfe"),
])
def test_adalight_header_and_full_repeats(transports, count, header):
    device = outputs.open_output(SERIAL)
    data = b"\xff\x00\x33" * count
    assert device.send_frame(data, 1.0, allow_short=True) == count
    device.send(data)
    assert [call.args[0] for call in transports.usb.write.call_args_list] == [header + data] * 2
    assert device.full_frames == 2 and device.short_frames == 0
    assert device.wire_bytes == 2 * (6 + count * 3)
    assert device.write_seconds == 0
    transports.clock.sleep.assert_called_once_with(pytest.approx((count * 3 + 6)*10/115200))


def test_serial_fps_respects_line_capacity():
    assert outputs.output_limit(SERIAL, 93) == 34
    assert outputs.output_limit(SERIAL, 1200) == 2
    assert outputs.output_limit(dict(SERIAL, generic_baud=500000), 93) == 60
    for n in (0, -1, True, 1.5, 1201):
        with pytest.raises(ValueError):
            outputs.output_limit(SERIAL, n)


@pytest.mark.parametrize("n", [1, 93, 480, 481, 960, 1200])
def test_ddp_rgb_offset_push_and_sequence(transports, n):
    device = outputs.open_output(WLED)
    transports.serial.assert_not_called()
    transports.socket.assert_called_once_with(2, 2)
    assert device.path == "192.168.2.31:4048" and device.model == "WLED DDP"
    assert not transports.udp.bind.called and not transports.udp.sendto.called
    data = bytes(i % 251 for i in range(n * 3))
    assert device.send_frame(data, 5.5, allow_short=True) == n
    calls = transports.udp.sendto.call_args_list
    assert len(calls) == (n+479)//480
    collected = bytearray()
    for i, call in enumerate(calls):
        packet, target = call.args
        assert target == ("192.168.2.31", 4048)
        assert 13 <= len(packet) <= 1450
        flags, seq, dtype, output, offset, size = struct.unpack("!BBBBIH", packet[:10])
        assert (flags, seq, dtype, output) == (0x41 if i == len(calls)-1 else 0x40, i+1, 11, 1)
        assert offset == len(collected) and size == len(packet)-10 and size % 3 == 0
        collected.extend(packet[10:])
    assert collected == data
    assert device.full_frames == 1 and device.short_frames == 0
    assert device.wire_bytes == len(data)+10*len(calls)


def test_wled_sequence_wrap(transports):
    device = outputs.open_output(WLED)
    for _ in range(16):
        device.send(b"\0\1\2")
    calls = transports.udp.sendto.call_args_list
    assert calls[0].args[0] == bytes.fromhex("41 01 0b 01 00 00 00 00 00 03 00 01 02")
    assert [call.args[0][1] for call in calls] == [*range(1,16), 1]


@pytest.mark.parametrize("cfg", [SERIAL, WLED])
def test_incomplete_or_failed_output(transports, cfg):
    device = outputs.open_output(cfg)
    writer = transports.usb.write if cfg == SERIAL else transports.udp.sendto
    for failure in (lambda *args: 1, OSError("unavailable")):
        writer.side_effect = failure
        with pytest.raises(DeviceError):
            device.send(b"rgb")
        assert device.full_frames == device.wire_bytes == 0


@pytest.mark.parametrize("cfg", [SERIAL, WLED])
def test_open_failure_does_not_switch_protocol(transports, cfg):
    factory, other = ((transports.serial, transports.socket) if cfg == SERIAL
                      else (transports.socket, transports.serial))
    factory.side_effect = OSError("busy")
    with pytest.raises(DeviceError):
        outputs.open_output(cfg)
    other.assert_not_called()


@pytest.mark.parametrize("cfg", [SERIAL, WLED])
def test_invalid_pixels_close_and_reuse(transports, cfg):
    device = outputs.open_output(cfg)
    for payload in (b"", b"x", b"abcd", b"rgb"*1201, 1):
        with pytest.raises(DeviceError):
            device.send(payload)
    device.close()
    device.close()
    with pytest.raises(DeviceError):
        device.send(b"rgb")
    handle = transports.usb if cfg == SERIAL else transports.udp
    handle.close.assert_called_once_with()
    transports.udp.sendto.assert_not_called()
    transports.usb.write.assert_not_called()
