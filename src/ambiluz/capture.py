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
import os
import ctypes
import logging
import threading
import time
from ctypes import wintypes

import numpy as np

from .i18n import _
from .capture_options import ASPECTS, label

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


_UNSAMPLED = object()


def foreground_is_fullscreen(mon, window=_UNSAMPLED):
    # A null HWND is itself an observation. Never replace it with a second
    # foreground query whose result might belong to the next window.
    if window is _UNSAMPLED:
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


# Only the chooser enumerates titles. Identity, geometry and capture state use
# handles + thread/process IDs + class, never application titles or paths.
_ENUMWINDOWS = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_user32.EnumWindows.argtypes = [_ENUMWINDOWS, wintypes.LPARAM]
_user32.EnumWindows.restype = wintypes.BOOL
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD
for _fn in (_user32.IsWindow, _user32.IsWindowVisible, _user32.IsIconic):
    _fn.argtypes = [wintypes.HWND]
    _fn.restype = wintypes.BOOL
for _fn in (_user32.GetClassNameW, _user32.GetWindowTextW):
    _fn.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _fn.restype = ctypes.c_int
_user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user32.GetClientRect.restype = wintypes.BOOL
_user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
_user32.ClientToScreen.restype = wintypes.BOOL
try:
    _dwm_attr = ctypes.WinDLL("dwmapi").DwmGetWindowAttribute
    _dwm_attr.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    _dwm_attr.restype = ctypes.c_long
except (OSError, AttributeError):
    _dwm_attr = None


class TargetPaused(CaptureError):
    """A selected source is unavailable. No desktop fallback is allowed."""


class WindowGone(TargetPaused):
    pass


def _identity(hwnd):
    if not hwnd or not _user32.IsWindow(hwnd):
        return None
    process = wintypes.DWORD()
    thread = _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process))
    class_name = ctypes.create_unicode_buffer(256)
    if not thread or not _user32.GetClassNameW(hwnd, class_name, len(class_name)):
        return None
    return int(hwnd), int(process.value), int(thread), class_name.value


def _visible(hwnd):
    if not _user32.IsWindowVisible(hwnd) or _user32.IsIconic(hwnd):
        return False
    cloaked = wintypes.DWORD()
    if _dwm_attr and _dwm_attr(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0:
        return not cloaked.value
    return True


def window_choices():
    """Called on demand from Settings. Skip hidden windows and Studio itself."""
    choices = []
    excluded = {_user32.GetShellWindow(), _user32.GetDesktopWindow()}

    def collect(hwnd, _param):
        if hwnd in excluded or not _visible(hwnd):
            return True
        identity = _identity(hwnd)
        if identity and identity[1] != os.getpid():
            title = ctypes.create_unicode_buffer(160)
            if _user32.GetWindowTextW(hwnd, title, len(title)):
                text = " ".join(title.value.split())
                if text:
                    choices.append((text, identity))
        return True

    _user32.EnumWindows(_ENUMWINDOWS(collect), 0)
    return choices


def _client_rect(target):
    if not target:
        raise TargetPaused(label("manual"))
    hwnd = target[0]
    if _identity(hwnd) != target:
        raise WindowGone(label("gone"))
    # This is a visible crop of the desktop, not window-surface capture.
    # Never sample the contents of a different foreground application.
    if not _visible(hwnd) or _user32.GetForegroundWindow() != hwnd:
        raise TargetPaused(label("inactive"))
    rect = wintypes.RECT()
    if not _user32.GetClientRect(hwnd, ctypes.byref(rect)):
        raise TargetPaused(label("inactive"))
    origin, end = wintypes.POINT(rect.left, rect.top), wintypes.POINT(rect.right, rect.bottom)
    for point in (origin, end):
        if not _user32.ClientToScreen(hwnd, ctypes.byref(point)):
            raise TargetPaused(label("inactive"))
    if end.x <= origin.x or end.y <= origin.y:
        raise TargetPaused(label("inactive"))
    return origin.x, origin.y, end.x - origin.x, end.y - origin.y


def pick_display(displays, index, name=""):
    if name:
        for item in displays:
            if item[0] == name:
                return item
        raise TargetPaused(label("missing"))
    if index == -1 and displays:
        return next((item for item in displays if item[5]), displays[0])
    if 0 <= index < len(displays):
        return displays[index]
    raise TargetPaused(label("missing"))


def source_rect(mon, rect):
    """Convert a validated monitor-local selection to virtual desktop pixels."""
    if not isinstance(rect, (list, tuple)) or len(rect) != 4 or any(type(v) is not int for v in rect):
        raise TargetPaused(label("bad"))
    x, y, w, h = rect
    if min(x, y) < 0 or min(w, h) < 1 or x + w > mon[3] or y + h > mon[4]:
        raise TargetPaused(label("bad"))
    return mon[1] + x, mon[2] + y, w, h


def center_crop(rect, aspect):
    if aspect in ("auto", "native"):
        return rect
    if aspect not in ASPECTS:
        raise TargetPaused(label("bad"))
    x, y, width, height = rect
    a, b = ASPECTS[aspect]
    w = max(1, min(width, round(height * a / b)))
    h = max(1, min(height, round(width * b / a)))
    return x + (width - w) // 2, y + (height - h) // 2, w, h


def window_display(displays, rect):
    x, y, w, h = rect
    for mon in displays:
        if (mon[1] <= x and mon[2] <= y and
                x + w <= mon[1] + mon[3] and y + h <= mon[2] + mon[4]):
            return mon
    raise TargetPaused(label("cross"))


def crop_dxgi(frame, mon, rect):
    """Slice before resampling. Reject stale DXGI surfaces after a mode change."""
    x, y, w, h = rect
    x, y = x - mon[1], y - mon[2]
    if (frame.shape[:2] != (mon[4], mon[3]) or min(x, y) < 0
            or x + w > mon[3] or y + h > mon[4]):
        raise CaptureError(label("bad"))
    return frame[y:y+h, x:x+w]


# -------------------------------------------------------------- resampling
_idx_cache = {}


def _indices(n_src, n_dst):
    key = (n_src, n_dst)
    a = _idx_cache.get(key)
    if a is None:
        a = np.minimum(((np.arange(n_dst) + 0.5) * n_src / n_dst).astype(np.intp), n_src - 1)
        if len(_idx_cache) >= 128:
            _idx_cache.clear()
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
    # Narrow selections must not allocate an unbounded temporary image.
    if h > 2 * w:
        return max(8, round(2 * W * w / h)), 2 * W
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
        self.old_bitmap = _gdi32.SelectObject(self.mdc, self.hbm)
        if not self.old_bitmap:
            self.close()
            raise CaptureError("GDI: SelectObject failed")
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
            if getattr(self, "old_bitmap", None):
                _gdi32.SelectObject(self.mdc, self.old_bitmap)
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
        self.panel_size = None  # physical monitor before cropping the sampled frame
        self.focus_serial = 0
        self._focus_pending = False
        self.backend_name = ""
        self.fullscreen = False
        self._lock = threading.Lock()
        self._want = False
        self._gen = 0
        self._wake = threading.Event()
        self._thread = None
        self._dxgi_bad = set()       # monitors where DXGI does not work (for this run)

        self._window = None
        self.last_capture_at = 0.0
        from .site_sampler import SiteSampler
        self.allow_browser_check = False
        self._anime_hint = False
        self._sampling_reason = "unavailable"
        self._sites = SiteSampler()
        self.missed_frames = 0
        self.grab_errors = 0
        self.late_frames = 0

    def stats(self):
        with self._lock:
            return dict(fresh=self.frame_count, missed=self.missed_frames,
                        errors=self.grab_errors, late=self.late_frames,
                        last_capture_at=self.last_capture_at)

    @property
    def window_target(self):
        with self._lock:
            return self._window

    def select_window(self, target):
        self.configure_source({}, target)

    def configure_source(self, changes, target=None):
        """Commit a draft and invalidate late frames from the previous source."""
        with self._lock:
            with self.cfg.lock:
                for key, value in changes.items():
                    self.cfg.set(key, value)
                if changes.get("capture_aspect") == "auto":
                    self.cfg.select_sync_region("auto")
            # Session only. Never use a saved HWND after a restart.
            self._window = tuple(target) if target else None
            self._gen += 1
            self._focus_pending = False
            self._invalidate()
        self._wake.set()

    def _invalidate(self):
        self.frame = self.screen_size = None
        self._anime_hint = False
        self._sampling_reason = "unavailable"
        self._sites.reset()
        self.last_capture_at = 0.0
        self.fullscreen = False

    def _pick_monitor(self, displays=None):
        return pick_display(monitors() if displays is None else displays,
                            int(self.cfg["monitor"]), self.cfg["capture_display"])

    def _resolve(self, displays):
        source = self.cfg["capture_source"]
        aspect = self.cfg["capture_aspect"]
        if source == "window":
            raw = _client_rect(self.window_target)
            mon = window_display(displays, raw)
        elif source in ("region", "monitor"):
            mon = self._pick_monitor(displays)
            raw = source_rect(mon, self.cfg["capture_rect"]) if source == "region" else mon[1:5]
        else:
            raise TargetPaused(label("bad"))
        return mon, center_crop(raw, aspect), raw

    def _auto_frame(self, source, mon, window=_UNSAMPLED):
        if self.cfg["capture_aspect"] != "auto" or self.cfg["sync_region"] != "auto":
            return False
        if source in ("window", "region"):
            return True
        if window is _UNSAMPLED:
            return foreground_is_fullscreen(mon)
        return foreground_is_fullscreen(mon, window)

    def _focus_sample(self, source, mon, target):
        window = _user32.GetForegroundWindow()
        if source == "window" and (not target or target[0] != window):
            raise TargetPaused(label("inactive"))
        return window, self._auto_frame(source, mon, window)

    def forget_screen(self):
        """Explicitly cycle to the next full monitor, never reusing a region."""
        displays = monitors()
        if displays:
            try:
                index = displays.index(self._pick_monitor(displays))
            except TargetPaused:
                index = -1
            nxt = (index + 1) % len(displays)
            self.configure_source(dict(monitor=nxt, capture_display=displays[nxt][0],
                                       capture_source="monitor"))

    def start(self):
        with self._lock:
            if self.state in ("starting", "running"):
                return
            self.state = "starting"
            self.message = _("Iniciando captura de pantalla…")
            self._gen += 1
            self._focus_pending = False
            self._want = True
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="capture", daemon=True)
                self._thread.start()
        self._wake.set()

    def stop(self):
        with self._lock:
            self._gen += 1
            self._focus_pending = False
            self._want = False
            self.state = "idle"
            self.message = ""
            self._invalidate()
        self._wake.set()

    def snapshot(self):
        """Read a consistent sample even if the grabber publishes between ticks."""
        with self._lock:
            return self.frame, self.frame_count, self.fullscreen

    def sync_snapshot(self):
        with self._lock:
            return self.frame, self.frame_count, self.fullscreen, self.focus_serial

    def timed_snapshot(self):
        """Frame, generation counters and monotonic capture timestamp in one read."""
        with self._lock:
            return self.frame, self.frame_count, self.fullscreen, self.focus_serial, self.last_capture_at

    def timed_site_snapshot(self):
        """Keep frame and mode coherent even if the next grab arrives mid-tick."""
        with self._lock:
            return (self.frame, self.frame_count, self.fullscreen, self.focus_serial,
                    self.last_capture_at, self._anime_hint, self._sampling_reason)

    def poll(self):
        """Latest frame (H, W, 3) uint8 RGB or None."""
        with self._lock:
            return self.frame

    # ---------------------------------------------------------- worker
    def _set(self, gen, state, message):
        with self._lock:
            if gen == self._gen and self._want:
                self.state, self.message = state, message

    def _open(self, mon, skip_dxgi=False, rect=None):
        w, h = (rect or mon[1:5])[2:]
        W, H = small_size(w, h, self.WIDTH)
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

    def _read(self, backend, mon, rect, raw, source, target):
        x, y, w, h = rect
        W, H = small_size(w, h, self.WIDTH)
        if backend.small:
            # GDI scales the selected pixels directly into the small DIB.
            backend.mon = (mon[0], x, y, w, h, mon[5])
        image = backend.grab()
        if source == "window":
            if target != self.window_target or _client_rect(target) != raw:
                raise TargetPaused(label("inactive"))
        if image is None or backend.small:
            return image
        return downscale(crop_dxgi(image, mon, rect), W, H)

    def _browser_mode(self, window, rect, stamp):
        """Only inspect the active browser if it intersects the selected area."""
        with self._lock:
            if not self.allow_browser_check or self.cfg["sync_sampling"] != "auto":
                if self._sites.active:
                    self._sites.reset()
                return False, "unavailable"
            visible = False
            try:
                x, y, w, h = rect
                area = wintypes.RECT()
                visible = bool(window and _user32.GetWindowRect(window, ctypes.byref(area))
                               and min(x+w, area.right) > max(x, area.left)
                               and min(y+h, area.bottom) > max(y, area.top))
            except (OSError, ValueError, AttributeError):
                pass
            return self._sites.poll(window if visible else None, stamp, self.cfg,
                                    lambda: self.allow_browser_check)

    def sampling_for(self, sequence):
        with self._lock:
            if self.frame_count != sequence:
                return False, "unavailable"
            return self._anime_hint, self._sampling_reason

    def anime_for(self, sequence):
        return self.sampling_for(sequence)[0]

    def _publish(self, gen, image, size, fullscreen, window, previous_window, timestamp,
                 opening=None, anime_hint=False, sampling_reason="unavailable", panel_size=None):
        with self._lock:
            if not self._want or gen != self._gen:
                return previous_window
            crossed = opening is not None and opening[0] != window
            torn = opening is not None and opening != (window, fullscreen)
            changed = bool(previous_window and previous_window != window)
            if image is None or torn or (previous_window and not window):
                # Never attach new focus, aspect or timing to old pixels. A
                # run of rejected grabs is one pending event, even A→B→A.
                self._focus_pending |= crossed or changed
                self.missed_frames += 1
                return previous_window
            if window and (self._focus_pending or changed):
                self.focus_serial += 1
                self._focus_pending = False
            self.fullscreen = fullscreen
            self.screen_size = size
            self.panel_size = panel_size
            self.frame = image
            self.frame_count += 1
            self.last_capture_at = timestamp
            self._anime_hint = anime_hint
            self._sampling_reason = sampling_reason
            return window or previous_window

    def _failed(self, gen, error):
        with self._lock:
            if gen != self._gen or not self._want:
                return
            self._invalidate()
            self.missed_frames += 1
            if isinstance(error, WindowGone):
                self._window = None
            if not isinstance(error, TargetPaused):
                self.grab_errors += 1
            self.state = "starting"
            self.message = (str(error) if isinstance(error, TargetPaused) else
                            f"{_('Pantalla no disponible; reintentando…')} ({error})")

    def _run(self):
        # All Win32 positions must use physical pixels, also between monitors
        # with different scale factors. Only change our dedicated worker.
        awareness = getattr(_user32, "SetThreadDpiAwarenessContext", None)
        if awareness:
            awareness.argtypes = [ctypes.c_void_p]
            awareness.restype = ctypes.c_void_p
            awareness(ctypes.c_void_p(-4))  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        backend, cur_gen, fails, dxgi_fails = None, None, 0, 0
        previous_window = last_rect = opened = None
        while True:
            with self._lock:
                want, gen = self._want, self._gen
            if not want or gen != cur_gen:
                if backend is not None:
                    backend.close()
                    backend = None
                previous_window = last_rect = opened = None
                fails = dxgi_fails = 0
                if not want:
                    cur_gen = None
                    self._wake.wait()
                    self._wake.clear()
                    continue
                cur_gen = gen
            t0 = time.perf_counter()
            try:
                source = self.cfg["capture_source"]
                target = self.window_target
                mon, rect, raw = self._resolve(monitors())
                size = rect[2:]
                key = (mon, small_size(*size, self.WIDTH), self.cfg["capture_backend"])
                if backend is not None and key != opened:
                    backend.close()
                    backend = None
                if backend is None:
                    backend = self._open(mon, skip_dxgi=dxgi_fails >= 3 or mon[0] in self._dxgi_bad,
                                         rect=rect)
                    self.backend_name, opened = backend.name, key
                if rect != last_rect:
                    with self._lock:
                        if gen == self._gen:
                            self._invalidate()
                    last_rect = rect
                opening = self._focus_sample(source, mon, target)
                image = self._read(backend, mon, rect, raw, source, target)
                stamp = time.perf_counter()
                window, fullscreen = self._focus_sample(source, mon, target)
                hint, reason = False, "unavailable"
                if image is not None and opening == (window, fullscreen) and gen == self._gen:
                    hint, reason = self._browser_mode(window, rect, stamp)
                previous_window = self._publish(gen, image, size, fullscreen, window,
                                                previous_window, stamp, opening, hint, reason, mon[3:5])
                self._set(gen, "running", f"{label(source)} · {_short_name(mon[0])} "
                                          f"({size[0]}×{size[1]}) · {backend.name}")
                fails = dxgi_fails = 0
            except Exception as exc:  # the target may disappear at any point
                if backend is not None:
                    if isinstance(exc, DXGIUnusable):
                        dxgi_fails = 3
                        self._dxgi_bad.add(mon[0])
                    elif backend.name == "DXGI" and not isinstance(exc, TargetPaused):
                        dxgi_fails += 1
                    backend.close()
                    backend = None
                self._failed(gen, exc)
                fails += 1
                self._wake.wait(.20 if isinstance(exc, TargetPaused) else min(3.0, .5 * fails))
                self._wake.clear()
                continue
            fps = self.FAST_DXGI_FPS if backend.name == "DXGI" and int(self.cfg["fps"]) > self.FPS else self.FPS
            elapsed = time.perf_counter() - t0
            if elapsed < 1.0 / fps:
                time.sleep(1.0 / fps - elapsed)
            else:
                with self._lock:
                    self.late_frames += int(elapsed * fps)
