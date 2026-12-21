"""Explicit outputs for standard Adalight serial controllers and WLED DDP.

No scans or model queries. An output is opened only after validating the
user-selected destination. The engine supplies pixels in physical wire order.
"""

import ipaddress
import re
import socket
import struct
import time

from .device import DeviceError

BAUD_RATES = (115200, 230400, 250000, 500000, 1000000)
MAX_LEDS = 4 * 300  # four custom-layout spin boxes
DDP_PORT = 4048
DDP_DATA_BYTES = 1440  # 480 whole RGB pixels, plus a 10-byte DDP header
_LAN = tuple(ipaddress.IPv4Network(cidr) for cidr in
             ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def _settings(cfg):
    try:
        kind = cfg["output_type"]
        if kind == "adalight":
            port, baud = cfg["generic_port"], cfg["generic_baud"]
            if not isinstance(port, str) or not re.fullmatch(
                    r"COM[1-9][0-9]{0,3}", port.strip(), re.ASCII | re.IGNORECASE):
                raise ValueError("Select an explicit Adalight COM port")
            if type(baud) is not int or baud not in BAUD_RATES:
                raise ValueError("Unsupported Adalight baud rate")
            return kind, port.strip().upper(), baud
        if kind == "wled":
            text = cfg["wled_ip"]
            if not isinstance(text, str):
                raise ValueError("Enter a WLED LAN IPv4 address")
            address = ipaddress.IPv4Address(text.strip())
            # Do not infer a subnet mask or allow common /24 network and
            # broadcast addresses. SO_BROADCAST also stays disabled.
            if (not any(address in net for net in _LAN)
                    or address.packed[-1] in (0, 255)):
                raise ValueError("Enter a private WLED host address")
            return kind, str(address), None
    except (KeyError, TypeError) as exc:
        raise ValueError("Incomplete output configuration") from exc
    raise ValueError("Select an Adalight or WLED output")


def validate_output(cfg):
    """Check an optional output without touching the network or a device."""
    _settings(cfg)


def output_limit(cfg, n):
    """FPS cap with headroom for 8N1 serial transmission and a six-byte header."""
    kind, _, baud = _settings(cfg)
    if type(n) is not int or not 1 <= n <= MAX_LEDS:
        raise ValueError("Invalid LED count")
    if kind == "wled":
        return 60
    return max(1, min(60, int(baud * .85 / (10 * (6 + 3 * n)))))


def open_output(cfg):
    """Create one explicitly selected output. No fallback to other protocols."""
    kind, target, baud = _settings(cfg)
    try:
        return _Adalight(target, baud) if kind == "adalight" else _Wled(target)
    except (ImportError, OSError, ValueError) as exc:
        raise DeviceError(f"{target}: {exc}") from exc


class _Output:
    serial = None

    def __init__(self, path):
        self.path = path
        self._handle = None
        self.full_frames = self.short_frames = self.wire_bytes = 0
        self.write_seconds = 0.0
        self._ready = 0.0

    def close(self):
        handle, self._handle = self._handle, None
        self._ready = 0.0
        if handle is not None:
            try:
                handle.close()
            except OSError:
                pass

    def wait_until_ready(self):
        delay = self._ready - time.perf_counter()
        if delay > 0:
            time.sleep(delay)

    def send(self, data):
        self.send_frame(data, time.monotonic())

    def send_frame(self, data, now, allow_short=False):
        """Always send a complete frame, even when identical to the last one."""
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise DeviceError("Expected RGB bytes")
        data = bytes(data)
        if not data or len(data) % 3 or len(data) > 3 * MAX_LEDS:
            raise DeviceError("Invalid RGB frame size")
        self.wait_until_ready()
        handle = self._handle
        if handle is None:
            raise DeviceError("Output closed")
        started = time.perf_counter()
        try:
            self._write(handle, data, started)
        except (OSError, ValueError) as exc:
            raise DeviceError(f"{self.path}: {exc}") from exc
        self.write_seconds += time.perf_counter() - started
        self.full_frames += 1
        return len(data) // 3


class _Adalight(_Output):
    model = "Adalight"

    def __init__(self, port, baud):
        import serial

        super().__init__(port)
        self.baud = baud
        self._handle = serial.Serial(port, baud, bytesize=8, parity="N", stopbits=1,
                                     timeout=0, write_timeout=0.5)

    def _write(self, handle, data, started):
        # Adafruit Adalight.pde uses count minus one and an XOR checksum.
        hi, lo = divmod(len(data) // 3 - 1, 256)
        packet = b"Ada" + bytes((hi, lo, hi ^ lo ^ 0x55)) + data
        if handle.write(packet) != len(packet):
            raise DeviceError(f"{self.path}: incomplete serial write")
        self.wire_bytes += len(packet)
        self._ready = started + len(packet) * 10 / self.baud


class _Wled(_Output):
    model = "WLED DDP"

    def __init__(self, host):
        super().__init__(f"{host}:{DDP_PORT}")
        self._target = (host, DDP_PORT)
        self._sequence = 0
        self._handle = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self._handle.settimeout(0.1)
        except OSError:
            self.close()
            raise

    def _write(self, handle, data, started):
        # DDP v1, RGB8 type 0x0B, default display ID 1. Byte offsets and lengths
        # are big endian. Only the final packet asks the display to present.
        for offset in range(0, len(data), DDP_DATA_BYTES):
            part = data[offset:offset + DDP_DATA_BYTES]
            final = offset + len(part) == len(data)
            self._sequence = self._sequence % 15 + 1
            packet = struct.pack("!BBBBIH", 0x41 if final else 0x40, self._sequence,
                                 0x0B, 1, offset, len(part)) + part
            if handle.sendto(packet, self._target) != len(packet):
                raise DeviceError(f"{self.path}: incomplete DDP datagram")
            self.wire_bytes += len(packet)
