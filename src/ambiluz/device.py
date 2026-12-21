"""Serial link to Skydimo controllers on Windows (CH340 → COMx, 115200 8N1).

Adalight-style protocol over pyserial:
    'A' 'd' 'a' 0x00 count_hi count_lo  R G B  R G B ...
Model query: send "Moni-A", the controller answers "MODEL,serial\\r\\n".
The controller turns the LEDs off when frames stop, so they are resent continuously.
Windows opens COM ports exclusively, so "access denied" means another program
(usually the official Skydimo app) already has the port.
"""

import re
import time

from .i18n import _

SERIAL_VID = "1a86"
SERIAL_PIDS = {"7523"}
BAUD = 115200
SKA134_FRAME_LEDS = 93
SKA134_LEFT_EDGE_START = 72
LEFT_EDGE_HOLD_SECONDS = 0.15
FULL_REFRESH_SECONDS = 0.25
COLOR_DELTA = 2
SKA134_WIRE_UTILIZATION = 0.95


def _port_number(name):
    m = re.search(r"(\d+)$", name or "")
    return int(m.group(1)) if m else 0


def list_ports():
    try:
        from serial.tools import list_ports as lp
    except ImportError:
        return []
    out = []
    for p in sorted(lp.comports(), key=lambda p: _port_number(p.device)):
        vid = f"{p.vid:04x}" if p.vid is not None else None
        pid = f"{p.pid:04x}" if p.pid is not None else None
        out.append({
            "path": p.device,
            "vid": vid,
            "pid": pid,
            "likely": vid == SERIAL_VID and pid in SERIAL_PIDS,
        })
    return out


class DeviceError(Exception):
    pass


class SerialDevice:
    def __init__(self, path):
        self.path = path
        self.port = None
        self.model = None
        self.serial = None
        self._last_sent_frame = None
        self._last_full_at = 0.0
        self._next_write_at = 0.0
        self._left_motion_until = 0.0
        self.full_frames = 0
        self.short_frames = 0
        self.wire_bytes = 0
        self.write_seconds = 0.0

    # ------------------------------------------------------------------
    def open(self):
        try:
            import serial
        except ImportError as e:
            raise DeviceError("Missing Python package 'pyserial' (pip install pyserial)") from e
        try:
            self.port = serial.Serial(self.path, BAUD, bytesize=8, parity="N", stopbits=1,
                                      timeout=0, write_timeout=0.5)
        except serial.SerialException as e:
            text = str(e)
            if "PermissionError" in text or "denied" in text.lower() or "denegado" in text.lower() \
                    or "(5," in text or "(13," in text:
                raise DeviceError(f"{self.path} {_('está en uso por otro programa')}. "
                                  + _("Cierra la app oficial de Skydimo u otros programas que usen el puerto.")) from e
            raise DeviceError(f"{_('No se puede abrir')} {self.path}: {text}") from e
        try:
            self.port.reset_input_buffer()
            self.port.reset_output_buffer()
        except Exception:  # noqa: BLE001
            pass

    def close(self):
        self._last_sent_frame = None
        self._next_write_at = 0.0
        self._left_motion_until = 0.0
        if self.port is not None:
            try:
                self.port.close()
            except Exception:  # noqa: BLE001
                pass
            self.port = None

    # ------------------------------------------------------------------
    def query(self, tries=3, timeout=0.35):
        """Ask the model. Returns (model, serial_hex) or (None, None)."""
        for _i in range(tries):
            try:
                self.port.reset_input_buffer()
            except Exception as e:  # noqa: BLE001
                raise DeviceError(str(e)) from e
            self._write_all(b"Moni-A")
            buf = b""
            end = time.monotonic() + timeout
            while time.monotonic() < end and b"\n" not in buf:
                try:
                    n = self.port.in_waiting
                    if n:
                        buf += self.port.read(n)
                    else:
                        time.sleep(0.01)
                except Exception as e:  # noqa: BLE001
                    raise DeviceError(str(e)) from e
            if b"," in buf:
                model, _sep, rest = buf.partition(b",")
                serial = rest.split(b"\r")[0].split(b"\n")[0]
                self.model = model.decode("ascii", "replace").strip()
                self.serial = serial.hex().upper()
                return self.model, self.serial
            time.sleep(0.1)
        return None, None

    # ------------------------------------------------------------------
    def _write_all(self, data):
        if self.port is None:
            raise DeviceError(_("No se pudo abrir el puerto"))
        try:
            written = self.port.write(data)
        except Exception as e:  # noqa: BLE001  (SerialTimeoutException / SerialException)
            if type(e).__name__ == "SerialTimeoutException":
                raise DeviceError(_("Tiempo de escritura agotado")) from e
            raise DeviceError(f"{_('Error de escritura')}: {e}") from e
        if written != len(data):
            raise DeviceError(_("Tiempo de escritura agotado"))

    def send(self, rgb_bytes):
        n = len(rgb_bytes) // 3
        header = bytes((0x41, 0x64, 0x61, 0x00, (n >> 8) & 0xFF, n & 0xFF))
        self._write_all(header + bytes(rgb_bytes))

    def wait_until_ready(self):
        remaining = self._next_write_at - time.perf_counter()
        if remaining > 0:
            time.sleep(remaining)

    def send_frame(self, rgb_bytes, now, allow_short=False):
        """Send the changed prefix, keeping the last sent colors for the omitted tail."""
        count = len(rgb_bytes) // 3
        full_count = count
        paced = self.model == "SKA134" and full_count == SKA134_FRAME_LEDS
        previous = self._last_sent_frame
        if (allow_short and paced and previous is not None and len(previous) == len(rgb_bytes)
                and now - self._last_full_at < FULL_REFRESH_SECONDS):
            count = 0
            for i in range(len(rgb_bytes) - 1, -1, -1):
                if abs(rgb_bytes[i] - previous[i]) > COLOR_DELTA:
                    count = i // 3 + 1
                    break
            if count > SKA134_LEFT_EDGE_START:
                self._left_motion_until = now + LEFT_EDGE_HOLD_SECONDS
            if now < self._left_motion_until and rgb_bytes != previous:
                count = full_count
            if count == 0:
                return 0

        payload_bytes = count * 3
        payload = rgb_bytes[:payload_bytes]
        if paced:
            self.wait_until_ready()
        # On Windows the write itself can spend much of the packet's wire time.
        submitted = time.perf_counter()
        self.last_submit_at = submitted
        self.send(payload)
        self.write_seconds += time.perf_counter() - submitted
        if paced:
            self._next_write_at = submitted + frame_wire_seconds(count) / SKA134_WIRE_UTILIZATION
        self.wire_bytes += 6 + payload_bytes
        if count < full_count:
            self._last_sent_frame = payload + previous[payload_bytes:]
            self.short_frames += 1
        else:
            self._last_sent_frame = rgb_bytes
            self._last_full_at = now
            self.full_frames += 1
        return count


def frame_wire_seconds(n_leds):
    return (6 + 3 * max(1, n_leds)) * 10 / BAUD


def max_fps(n_leds):
    """Max FPS that fit in 115200 baud (10 bits per byte), with margin."""
    return max(5, int(0.85 / frame_wire_seconds(n_leds)))
