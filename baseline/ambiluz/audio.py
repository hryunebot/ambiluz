"""System audio capture on Windows: WASAPI loopback ("what the PC is playing").

Uses the `soundcard` package.  Recording runs in its own thread with its own COM
(MTA) initialisation; WASAPI delivers no packets during silence, `soundcard`
turns that into zeros, so the thread never blocks forever.

Device values:
    @DEFAULT_MONITOR@        default output, loopback
    @DEFAULT_SOURCE@         default microphone
    loopback:<speaker id>    a specific output
    mic:<microphone id>      a specific input
"""

import ctypes
import threading
import time
import warnings

import numpy as np

from .i18n import _

RATE = 44100
RING = 4096


def _co_init():
    """Join the MTA in this thread.  `import soundcard` must come first: its first
    import initialises COM itself and fails if the thread already did."""
    import soundcard  # noqa: F401
    try:
        ctypes.windll.ole32.CoInitializeEx(None, 0)     # COINIT_MULTITHREADED
    except Exception:  # noqa: BLE001
        pass


def _in_mta_thread(fn, timeout=5.0):
    """Run fn() in a short-lived MTA thread (never touches the Qt/STA thread's COM)."""
    box = {}

    def run():
        try:
            _co_init()
            box["v"] = fn()
        except Exception as e:  # noqa: BLE001
            box["e"] = e

    t = threading.Thread(target=run, name="audio-enum", daemon=True)
    t.start()
    t.join(timeout)
    if "e" in box:
        raise box["e"]
    return box.get("v")


def list_sources():
    """[(value, label)] of available audio sources."""
    out = [("@DEFAULT_MONITOR@", _("Lo que suena en el PC (salida predeterminada)")),
           ("@DEFAULT_SOURCE@", _("Micrófono predeterminado"))]

    def enum():
        import soundcard as sc
        res = []
        for s in sc.all_speakers():
            res.append(("loopback:" + s.id, f"{_('Lo que suena en')}: {s.name}"))
        for m in sc.all_microphones():
            res.append(("mic:" + m.id, f"🎤 {m.name}"))
        return res

    try:
        out += _in_mta_thread(enum) or []
    except Exception:  # noqa: BLE001
        pass
    return out


def _open_device(device):
    import soundcard as sc
    if device in (None, "", "@DEFAULT_MONITOR@"):
        return sc.get_microphone(str(sc.default_speaker().id), include_loopback=True)
    if device == "@DEFAULT_SOURCE@":
        return sc.default_microphone()
    kind, _sep, dev_id = str(device).partition(":")
    if kind == "loopback":
        return sc.get_microphone(dev_id, include_loopback=True)
    if kind == "mic":
        return sc.get_microphone(dev_id)
    return sc.get_microphone(str(device), include_loopback=True)


class AudioCapture:
    def __init__(self):
        self.state = "idle"
        self.message = ""
        self.device = None
        self._lock = threading.Lock()
        self._buf = np.zeros(RING, np.float32)
        self._last = 0.0
        self._gen = 0
        self._error = None
        self.retry_at = 0.0

    def start(self, device):
        self.stop()
        self.device = device
        with self._lock:
            self._gen += 1
            gen = self._gen
        self._error = None
        self.state = "running"
        self.message = _("Escuchando audio")
        threading.Thread(target=self._run, args=(gen, device), name="audio", daemon=True).start()

    def _alive(self, gen):
        return gen == self._gen

    def _run(self, gen, device):
        try:
            _co_init()
            warnings.filterwarnings("ignore", message="data discontinuity")
            mic = _open_device(device)
            with mic.recorder(samplerate=RATE, channels=1, blocksize=512) as rec:
                while self._alive(gen):
                    x = rec.record(numframes=None)
                    if x is None or len(x) == 0:
                        time.sleep(0.005)
                        continue
                    x = np.asarray(x, np.float32).reshape(-1)
                    with self._lock:
                        if gen != self._gen:
                            break
                        if len(x) >= RING:
                            self._buf = x[-RING:].copy()
                        else:
                            self._buf = np.concatenate((self._buf[len(x):], x))
                        self._last = time.monotonic()
        except ImportError:
            if self._alive(gen):
                self._error = "Missing Python package 'soundcard' (pip install soundcard)"
        except Exception as e:  # noqa: BLE001
            if self._alive(gen):
                self._error = str(e) or type(e).__name__

    def window(self, n=2048):
        with self._lock:
            if time.monotonic() - self._last > 0.5:
                return np.zeros(n, np.float32)
            return self._buf[-n:].copy()

    def poll(self):
        err = self._error
        if err and self.state == "running":
            self._error = None
            self.stop()
            self.state = "error"
            self.message = f"Audio: {err}"
            self.retry_at = time.monotonic() + 3

    def stop(self):
        with self._lock:
            self._gen += 1            # the recording thread notices and exits by itself
        self.state = "idle"
        self.message = ""
