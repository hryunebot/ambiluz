"""Connection policy for Studio. Only the engine worker owns open outputs."""

from copy import deepcopy
import re
import time

from . import models, outputs
from .device import DeviceError, SerialDevice, SKA134_FRAME_LEDS, list_ports, max_fps
from .i18n import _


def _valid_segments(segments):
    return (isinstance(segments, list) and len(segments) == 4
            and all(type(n) is int and 0 <= n <= 300 for n in segments)
            and any(segments))


def skydimo_candidates(port="auto", preferred=None):
    """Filter enumerated ports before opening any. A USB bridge is only a hint."""
    if not isinstance(port, str):
        return []
    selected = port.strip().upper()
    if selected != "AUTO" and not re.fullmatch(r"COM[1-9][0-9]{0,3}", selected):
        return []
    paths = []
    for row in list_ports():
        path = str(row.get("path", "")).upper()
        if not re.fullmatch(r"COM[1-9][0-9]{0,3}", path):
            continue
        include = row.get("likely") if selected == "AUTO" else selected == path
        if include and path not in paths:
            paths.append(path)
    if preferred in paths:
        paths.remove(preferred)
        paths.insert(0, preferred)
    return paths


def _accept_model(port, requested, actual):
    # Auto must get an actual known model from the protocol handshake.
    # Unknown SK devices require both an explicit port and an explicit layout.
    if not re.fullmatch(r"SK[A-Z0-9]{3,14}", actual):
        return False
    if models.lookup(actual):
        return requested in ("auto", "custom", actual)
    return port != "auto" and requested != "auto"


class TransportMixin:
    def _init_transport(self):
        self.diag.update(connects=0, disconnects=0, reconnects=0, last_reconnect=None)
        self._transport_selection = None
        self._last_skydimo_path = None
        self._unconfirmed = {}

    @staticmethod
    def _validate_output(settings):
        if settings.get("output_type") == "skydimo":
            return
        outputs.validate_output(settings)
        if not _valid_segments(settings.get("generic_segments")):
            raise ValueError("Choose the LED count for at least one side")

    def set_output(self, settings):
        # Validate before touching the active output. Copy the editable list
        # so subsequent changes in the dialog cannot change this request.
        with self.cfg.lock:
            new = {k: deepcopy(settings.get(k, self.cfg[k])) for k in self._output}
            self._validate_output(new)
            for k, v in new.items():
                self.cfg.set(k, v)
            self._pending_output = new

    def reconnect(self):
        self._force_reconnect = True

    def _output_limit(self, n):
        if self.dev is not None:
            if self._output["output_type"] != "skydimo":
                return outputs.output_limit(self._output, n)
            if self.dev.model == "SKA134" and n == SKA134_FRAME_LEDS:
                return 60  # the SKA134 driver paces its own short packets
        return max_fps(n)

    def _close_device(self, msg):
        device, self.dev = self.dev, None
        self.detected_model = self.detected_serial = None
        self._last_wire_context = None
        self.device_msg = msg
        if device is not None:
            self.diag["disconnects"] += 1
            self.end_color_preview()
            try:
                device.close()
            except (DeviceError, OSError):
                pass  # a removed device can fail to close

    def _selection_key(self):
        if self._output["output_type"] != "skydimo":
            return (self._output["output_type"],)
        port, model = self.cfg["port"], self.cfg["model"]
        valid = model != "custom" or _valid_segments(self.cfg["custom_segments"])
        return (port, model, valid)

    def _obsolete(self):
        # A handshake can outlive a selection change or a suspend notification.
        return (not self.running or self.sleeping or self._force_reconnect
                or self._pending_output is not None
                or self._transport_selection != self._selection_key())

    def _connected(self, device, model, serial=None):
        if self._output["output_type"] == "skydimo":
            self._last_skydimo_path = device.path
        self.detected_model, self.detected_serial = model, serial
        self._last_wire_context = None
        self.dev = device
        self.device_msg = f"{_('Conectado')}: {model} · {device.path}"
        if self.diag["connects"]:
            self.diag["reconnects"] += 1
            self.diag["last_reconnect"] = time.strftime("%H:%M:%S")
        self.diag["connects"] += 1
        return True

    def _ensure_device(self, now):
        if self._pending_output is not None:
            with self.cfg.lock:
                self._output, self._pending_output = self._pending_output, None
            self._force_reconnect = True
            self.blink.clear()
        if self.sleeping or not self.running:
            self._unconfirmed.clear()
            self._close_device(_("Desconectado"))
            self.next_connect = 0.
            return False

        choice = self._selection_key()
        if self._force_reconnect or (self._transport_selection is not None
                                     and choice != self._transport_selection):
            self._force_reconnect = False
            self._unconfirmed.clear()
            self._close_device(_("Reconectando…"))
            self.next_connect = 0.
        if self.dev is not None:
            return True
        # Only claim the selection for devices opened here. Offline replays
        # can inject their own virtual wire without triggering enumeration.
        self._transport_selection = choice
        if now < self.next_connect:
            return False
        self.next_connect = now + 2.
        try:
            if self._output["output_type"] != "skydimo":
                self._validate_output(self._output)
                device = outputs.open_output(self._output)
                if self._obsolete():
                    device.close()
                    return False
                return self._connected(device, device.model)
            return self._open_skydimo(now, *choice)
        except (ValueError, DeviceError, OSError) as exc:
            self.device_msg = str(exc)
            return False

    def _open_skydimo(self, now, port, requested, valid):
        if (not valid or not isinstance(requested, str)
                or requested not in ("auto", "custom") and requested not in models.MODELS):
            self.device_msg = _("Modelo no reconocido")
            return False
        paths = skydimo_candidates(port, self._last_skydimo_path)
        # Avoid repeatedly waking unrelated CH340 bridges. Retry once after
        # boot, then back off. A removed port or explicit reconnect resets it.
        for absent in self._unconfirmed.keys() - set(paths):
            del self._unconfirmed[absent]
        message = _("No se encuentra la tira (¿está conectada por USB?)")
        for path in paths:
            if self._obsolete():
                return False
            attempts, retry, reason = self._unconfirmed.get(path, (0, 0., ""))
            if now < retry:
                message = reason
                continue
            device = SerialDevice(path)
            try:
                device.open()
                actual, serial = device.query(tries=1)
                if self._obsolete():
                    return False
                actual = actual.strip().upper() if isinstance(actual, str) else ""
                if _accept_model(port.strip().lower(), requested, actual):
                    self._unconfirmed.pop(path, None)
                    device.model = actual
                    return self._connected(device, actual, serial)
                message = f"{_('Modelo no reconocido')} · {path}"
                if re.fullmatch(r"SK[A-Z0-9]{3,14}", actual):
                    message += f" · {actual}"
                if port.strip().lower() == "auto":
                    delay = 30. if attempts or actual else 2.
                    self._unconfirmed[path] = (attempts + 1, now + delay, message)
            except (ValueError, DeviceError, OSError) as exc:
                message = str(exc)
            finally:
                if self.dev is not device:
                    device.close()
        self.device_msg = message
        return False
