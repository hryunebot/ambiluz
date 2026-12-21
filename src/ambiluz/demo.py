"""Offline preview. All pixels, audio and serial writes stay in memory."""

from pathlib import Path
import time

import numpy as np

from . import i18n
from .audio import AudioCapture
from .capture import ScreenCapture
from .config import Config
from .device import SerialDevice
from .engine import Engine


class DemoConfig(Config):
    """Read the portable defaults without persisting any demo changes."""

    def __init__(self):
        super().__init__(str(Path(__file__).resolve().parents[1] / "profile" / "config.json"))
        self.data.update(output_type="skydimo", model="auto", port="auto",
                         generic_port="", wled_ip="", short_frames_enabled=False,
                         autostart=False, capture_source="monitor", monitor=-1,
                         music_device="@DEFAULT_MONITOR@", power=True, mode="sync")

    def save(self, force=False):
        with self.lock:
            self.dirty = False


class _Gradient(ScreenCapture):
    """Each request synthesizes a fresh frame. No desktop, window or monitor APIs."""

    def __init__(self, cfg):
        super().__init__(cfg)
        x = np.arange(160, dtype=np.float32)[None, :] / 160
        y = np.arange(66, dtype=np.float32)[:, None] / 66
        angle = 2 * np.pi * (x + .32 * y)
        self._pattern = np.stack([125 + 95 * np.sin(angle + shift)
                                  for shift in (0, 2.09, 4.19)], axis=-1).astype(np.uint8)

    def start(self):
        self.state = "running"
        self.message = "DEMO · RGB 160×66"
        self.screen_size = (160, 66)
        self.backend_name = "DEMO"

    def stop(self):
        self.state, self.message = "idle", ""
        self.frame, self.last_capture_at = None, 0.

    def forget_screen(self):
        pass

    def timed_snapshot(self):
        return (*self.sync_snapshot(), self.last_capture_at)

    def sync_snapshot(self):
        if self.state != "running":
            return None, self.frame_count, False, 0
        with self._lock:
            self.frame = np.roll(self._pattern, self.frame_count % 160, axis=1)
            self.frame_count += 1
            self.last_capture_at = time.perf_counter()
            return self.frame, self.frame_count, False, 0


class _SilentAudio(AudioCapture):
    def start(self, device):
        self.device = device
        self.state, self.message = "running", "DEMO · Audio off"

    def window(self, n=2048):
        return np.zeros(n, np.float32)


class _MemoryStrip(SerialDevice):
    """Exercise the normal packet encoder without touching a serial port."""

    def __init__(self):
        super().__init__("DEMO")
        self.model = "SKA134"

    def open(self):
        raise RuntimeError("Demo output has no serial port")

    def wait_until_ready(self):
        pass

    def _write_all(self, data):
        pass


class DemoEngine(Engine):
    def __init__(self, cfg, self_check=False):
        if not isinstance(cfg, DemoConfig):
            raise TypeError("The demo requires an in-memory DemoConfig")
        super().__init__(cfg, demo=True)
        self.self_check = self_check
        self.capture = _Gradient(cfg)
        self.audio = _SilentAudio()
        self._ensure_device(0.)

    def _subscribe_power_events(self):
        pass

    def _ensure_device(self, now):
        if self.dev is None:
            self.dev = _MemoryStrip()
            self.detected_model = self.dev.model
            self.detected_serial = None
            self.device_msg = {
                "ru": "ДЕМО · Имитация ленты",
                "uk": "ДЕМО · Імітація стрічки",
            }.get(i18n.current, "DEMO · Simulated strip")
        self._force_reconnect = False
        return True

    def set_output(self, settings):
        raise ValueError("Real outputs are disabled in demo mode")

    def save_blink(self):
        raise ValueError("Trace files are disabled in demo mode")
