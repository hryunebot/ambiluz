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
            self.port.write(data)
        except Exception as e:  # noqa: BLE001  (SerialTimeoutException / SerialException)
            if type(e).__name__ == "SerialTimeoutException":
                raise DeviceError(_("Tiempo de escritura agotado")) from e
            raise DeviceError(f"{_('Error de escritura')}: {e}") from e

    def send(self, rgb_bytes):
        n = len(rgb_bytes) // 3
        header = bytes((0x41, 0x64, 0x61, 0x00, (n >> 8) & 0xFF, n & 0xFF))
        self._write_all(header + bytes(rgb_bytes))


def max_fps(n_leds):
    """Max FPS that fit in 115200 baud (10 bits per byte), with margin."""
    frame = 6 + 3 * max(1, n_leds)
    return max(5, int(BAUD / 10 / frame * 0.85))
