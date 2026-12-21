"""Screen capture on Windows.

Primary backend: DXGI Desktop Duplication (via the `dxcam` package). It reads the
compositor's surface on the GPU, costs ~4 ms per new frame at 1080p and also works
with borderless/flip-model games.  Fallback: GDI StretchBlt with HALFTONE, which
downscales on the fly (~20 ms per frame, no extra dependency).

All capture objects live in one persistent worker thread; `poll()` only returns
the latest downscaled frame.  Losing the duplication (lock screen, UAC prompt,
resolution change, resume from sleep) is not an error: the worker rebuilds the
capture and keeps going.

"""

import collections
import ctypes
import logging
import threading
import time
from ctypes import wintypes

import numpy as np

from .i18n import _

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)


class CaptureError(Exception):
    pass


# --------------------------------------------------------------- monitors
class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD),
                ("szDevice", wintypes.WCHAR * 32)]


_MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                      ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
_user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p, _MONITORENUMPROC, wintypes.LPARAM]
_user32.EnumDisplayMonitors.restype = wintypes.BOOL
_user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFOEXW)]
_user32.GetMonitorInfoW.restype = wintypes.BOOL
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.GetShellWindow.restype = wintypes.HWND
_user32.GetDesktopWindow.restype = wintypes.HWND
_user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user32.GetWindowRect.restype = wintypes.BOOL


def monitors():
    """[(device_name, x, y, w, h, primary)] sorted left → right (physical pixels)."""
    out = []

    def cb(hmon, _hdc, _rect, _lp):
        mi = _MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(mi)
        if _user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            r = mi.rcMonitor
            out.append((mi.szDevice, r.left, r.top, r.right - r.left, r.bottom - r.top,
                        bool(mi.dwFlags & 1)))
        return True

    _user32.EnumDisplayMonitors(None, None, _MONITORENUMPROC(cb), 0)
    out.sort(key=lambda m: (m[1], m[2]))
    return out


def _short_name(dev):
    return dev.replace("\\\\.\\", "")


def foreground_is_fullscreen(mon):
    window = _user32.GetForegroundWindow()
    if not window or window in (_user32.GetShellWindow(), _user32.GetDesktopWindow()):
        return False
    bounds = wintypes.RECT()
    if not _user32.GetWindowRect(window, ctypes.byref(bounds)):
        return False
    _, x, y, w, h, _ = mon
    edges = (bounds.left, bounds.top, bounds.right, bounds.bottom)
    return all(abs(actual - expected) <= 12
               for actual, expected in zip(edges, (x, y, x + w, y + h)))


# -------------------------------------------------------------- resampling
_idx_cache = {}


def _indices(n_src, n_dst):
    key = (n_src, n_dst)
    a = _idx_cache.get(key)
    if a is None:
        a = np.minimum(((np.arange(n_dst) + 0.5) * n_src / n_dst).astype(np.intp), n_src - 1)
        _idx_cache[key] = a
    return a


def downscale(img, W, H):
    """BGR(A) frame of any size → (H, W, 3) uint8 RGB, 2×2 supersampled."""
    h, w = img.shape[:2]
    ys = _indices(h, 2 * H)
    xs = _indices(w, 2 * W)
    s = img[ys[:, None], xs[None, :], :3].astype(np.uint16)
    s = s.reshape(H, 2, W, 2, 3).sum(axis=(1, 3)) >> 2
    return np.ascontiguousarray(s[:, :, ::-1], dtype=np.uint8)


def small_size(w, h, W):
    return W, max(8, int(round(W * h / max(1, w) / 2)) * 2)


# ---------------------------------------------------------------- backends
class DXGIUnusable(CaptureError):
    """Desktop duplication keeps losing access on this output (seen on some
    multi-GPU setups): dxcam recovers silently and returns black frames."""


class _DxcamLog(logging.Handler):
    """Counts dxcam's access-loss recoveries (and keeps them out of the console)."""

    def __init__(self):
        super().__init__(logging.WARNING)
        self.events = collections.deque(maxlen=32)

    def emit(self, record):
        try:
            if "access loss" in record.getMessage().lower():
                self.events.append(time.monotonic())
        except Exception:  # noqa: BLE001
            pass

    def recent(self, window=3.0):
        now = time.monotonic()
        return sum(1 for t in self.events if now - t < window)


_dxlog = _DxcamLog()


def _install_dxcam_log():
    lg = logging.getLogger("dxcam")
    if _dxlog not in lg.handlers:
        lg.addHandler(_dxlog)
        lg.propagate = False


class _DXGI:
    name = "DXGI"
    small = False
    STORM = 5                    # access losses within 3 s that mean "this output does not work"

    def __init__(self, mon):
        _install_dxcam_log()
        _dxlog.events.clear()
        import dxcam  # imported here so all its COM objects belong to the worker thread
        fac = getattr(dxcam, "__factory", None) or dxcam.DXFactory()   # module singleton
        where = None
        for di, outs in enumerate(fac.outputs):
            for oi, o in enumerate(outs):
                if o.devicename == mon[0]:
                    where = (di, oi)
        if where is None:
            raise CaptureError(f"DXGI: {_short_name(mon[0])} not found")
        self.cam = dxcam.create(device_idx=where[0], output_idx=where[1], output_color="BGRA")

    def grab(self):
        f = self.cam.grab(copy=False)             # None = screen did not change
        if _dxlog.recent() >= self.STORM:
            raise DXGIUnusable("DXGI keeps losing access to this screen")
        return f

    def close(self):
        try:
            self.cam.release()
        except Exception:  # noqa: BLE001
            pass
        self.cam = None


class _BIH(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


_user32.GetDC.argtypes = [wintypes.HWND]
_user32.GetDC.restype = wintypes.HDC
_user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
_gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
_gdi32.CreateCompatibleDC.restype = wintypes.HDC
_gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
_gdi32.CreateDIBSection.restype = wintypes.HBITMAP
_gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
_gdi32.SelectObject.restype = wintypes.HGDIOBJ
_gdi32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
_gdi32.SetBrushOrgEx.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
_gdi32.StretchBlt.argtypes = [wintypes.HDC] + [ctypes.c_int] * 4 + [wintypes.HDC] + \
    [ctypes.c_int] * 4 + [wintypes.DWORD]
_gdi32.StretchBlt.restype = wintypes.BOOL
_gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
_gdi32.DeleteDC.argtypes = [wintypes.HDC]


class _GDI:
    name = "GDI"
    small = True

    def __init__(self, mon, W, H):
        self.mon, self.W, self.H = mon, W, H
        self.sdc = _user32.GetDC(None)
        if not self.sdc:
            raise CaptureError("GDI: GetDC failed")
        self.mdc = _gdi32.CreateCompatibleDC(self.sdc)
        bih = _BIH(ctypes.sizeof(_BIH), W, -H, 1, 32, 0, 0, 0, 0, 0, 0)
        self.bits = ctypes.c_void_p()
        self.hbm = _gdi32.CreateDIBSection(self.mdc, ctypes.byref(bih), 0, ctypes.byref(self.bits), None, 0)
        if not self.hbm:
            self.close()
            raise CaptureError("GDI: CreateDIBSection failed")
        _gdi32.SelectObject(self.mdc, self.hbm)
        _gdi32.SetStretchBltMode(self.mdc, 4)           # HALFTONE: real averaging
        _gdi32.SetBrushOrgEx(self.mdc, 0, 0, None)
        self.view = np.ctypeslib.as_array(ctypes.cast(self.bits, ctypes.POINTER(ctypes.c_uint8)), (H, W, 4))

    def grab(self):
        _n, x, y, w, h, _p = self.mon
        if not _gdi32.StretchBlt(self.mdc, 0, 0, self.W, self.H, self.sdc, x, y, w, h, 0x00CC0020):
            raise CaptureError("GDI: StretchBlt failed")
        _gdi32.GdiFlush()
        return np.ascontiguousarray(self.view[:, :, 2::-1])

    def close(self):
        if getattr(self, "hbm", None):
            _gdi32.DeleteObject(self.hbm)
            self.hbm = None
        if getattr(self, "mdc", None):
            _gdi32.DeleteDC(self.mdc)
            self.mdc = None
        if getattr(self, "sdc", None):
            _user32.ReleaseDC(None, self.sdc)
            self.sdc = None


# ------------------------------------------------------------------- API
class ScreenCapture:
    WIDTH = 160
    FPS = 30
    FAST_DXGI_FPS = 60

    def __init__(self, cfg):
        self.cfg = cfg
        self.state = "idle"          # idle | starting | running | error
        self.message = ""
        self.frame = None
        self.frame_count = 0
        self.screen_size = None
        self.focus_serial = 0
        self.backend_name = ""
        self.fullscreen = False
        self._lock = threading.Lock()
        self._want = False
        self._gen = 0
        self._wake = threading.Event()
        self._thread = None
        self._dxgi_bad = set()       # monitors where DXGI does not work (for this run)

    def _pick_monitor(self):
        mons = monitors()
        if not mons:
            raise CaptureError(_("No se seleccionó ninguna pantalla"))
        idx = int(self.cfg["monitor"])
        if idx < 0 or idx >= len(mons):
            idx = next((i for i, m in enumerate(mons) if m[5]), 0)
        return mons[idx]

    def forget_screen(self):
        """'Choose another screen': cycle to the next monitor."""
        n = max(1, len(monitors()))
        cur = int(self.cfg["monitor"])
        if cur < 0:
            mons = monitors()
            cur = next((i for i, m in enumerate(mons) if m[5]), 0)
        self.cfg.set("monitor", (cur + 1) % n)

    def start(self):
        with self._lock:
            if self.state in ("starting", "running"):
                return
            self.state = "starting"
            self.message = _("Iniciando captura de pantalla…")
            self._gen += 1
            self._want = True
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="capture", daemon=True)
                self._thread.start()
        self._wake.set()

    def stop(self):
        with self._lock:
            self._gen += 1
            self._want = False
            self.state = "idle"
            self.message = ""
            self.frame = None
            self.fullscreen = False
        self._wake.set()

    def snapshot(self):
        """Read a consistent sample even if the grabber publishes between ticks."""
        with self._lock:
            return self.frame, self.frame_count, self.fullscreen

    def sync_snapshot(self):
        with self._lock:
            return self.frame, self.frame_count, self.fullscreen, self.focus_serial

    def poll(self):
        """Latest frame (H, W, 3) uint8 RGB or None."""
        with self._lock:
            return self.frame

    # ---------------------------------------------------------- worker
    def _set(self, gen, state, message):
        with self._lock:
            if gen == self._gen and self._want:
                self.state, self.message = state, message

    def _open(self, mon, skip_dxgi=False):
        W, H = small_size(mon[3], mon[4], self.WIDTH)
        pref = str(self.cfg["capture_backend"] or "auto").lower()
        errors = []
        if pref == "dxgi" or (pref == "auto" and not skip_dxgi):
            try:
                return _DXGI(mon)
            except Exception as e:  # noqa: BLE001
                errors.append(f"DXGI: {e}")
                if pref == "dxgi":
                    raise CaptureError(errors[-1]) from e
        try:
            return _GDI(mon, W, H)
        except Exception as e:  # noqa: BLE001
            errors.append(str(e))
            raise CaptureError("; ".join(errors)) from e

    def _run(self):
        backend, cur_gen, fails, dxgi_fails = None, None, 0, 0
        previous_window = None
        W = self.WIDTH
        H = 8
        while True:
            with self._lock:
                want, gen = self._want, self._gen
            if not want or gen != cur_gen:
                if backend is not None:
                    backend.close()
                    backend = None
                fails = dxgi_fails = 0
                if not want:
                    cur_gen = None
                    self._wake.wait()
                    self._wake.clear()
                    continue
                cur_gen = gen
                previous_window = None
            t0 = time.perf_counter()
            try:
                if backend is None:
                    mon = self._pick_monitor()
                    # DXGI opens but keeps failing to grab (driver quirks): use GDI until restart
                    backend = self._open(mon, skip_dxgi=dxgi_fails >= 3 or mon[0] in self._dxgi_bad)
                    W, H = small_size(mon[3], mon[4], self.WIDTH)
                    self.backend_name = backend.name
                    self._set(gen, "running", f"{_('Capturando pantalla')} {_short_name(mon[0])} "
                                              f"({mon[3]}×{mon[4]}) · {backend.name}")
                img = backend.grab()
                # Only a change counter leaves the capture worker. No window titles.
                window = _user32.GetForegroundWindow()
                fullscreen = self.cfg["sync_region"] == "auto" and foreground_is_fullscreen(mon)
                if img is None:
                    with self._lock:
                        if gen == self._gen and self._want:
                            self.fullscreen = fullscreen
                if img is not None:
                    small = img if backend.small else downscale(img, W, H)
                    with self._lock:
                        if gen == self._gen and self._want:
                            self.fullscreen = fullscreen
                            if window:
                                if previous_window and previous_window != window:
                                    self.focus_serial += 1
                                previous_window = window
                            self.screen_size = (mon[3], mon[4])
                            self.frame = small
                            self.frame_count += 1
                if fails:
                    fails = 0
                    self._set(gen, "running", self.message)
                if backend.name == "DXGI":
                    dxgi_fails = 0
            except Exception as e:  # noqa: BLE001
                if backend is not None:
                    if isinstance(e, DXGIUnusable):
                        dxgi_fails = 3            # straight to GDI, and remember it
                        self._dxgi_bad.add(mon[0])
                    elif backend.name == "DXGI":
                        dxgi_fails += 1
                    backend.close()
                    backend = None
                fails += 1
                self._set(gen, "starting", f"{_('Pantalla no disponible; reintentando…')} ({e})")
                self._wake.wait(min(3.0, 0.5 * fails))
                self._wake.clear()
                continue
            fps = self.FPS
            if backend.name == "DXGI" and int(self.cfg["fps"]) > self.FPS:
                fps = self.FAST_DXGI_FPS
            rest = 1.0 / fps - (time.perf_counter() - t0)
            if rest > 0:
                # Windows event waits are too coarse for the 60 Hz capture cadence.
                time.sleep(rest)
