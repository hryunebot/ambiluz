"""Windows desktop integration.

- SessionWatcher: lock/unlock (WTS), sleep/resume and display on/off (power
  broadcasts) through a hidden window in its own thread.
- Start on login (HKCU Run key), taskbar identity, UI language.
"""

import ctypes
import os
import sys
import threading
from ctypes import wintypes

APP_ID = "SrNoelll.Ambiluz"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "Ambiluz"

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_POWERBROADCAST = 0x0218
WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_LOCK = 0x7
WTS_SESSION_UNLOCK = 0x8
PBT_APMSUSPEND = 0x4
PBT_APMRESUMESUSPEND = 0x7
PBT_APMRESUMEAUTOMATIC = 0x12
PBT_POWERSETTINGCHANGE = 0x8013
NOTIFY_FOR_THIS_SESSION = 0


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]


# GUID_CONSOLE_DISPLAY_STATE {6FE69556-704A-47A0-8F24-C28D936FDA47}
GUID_CONSOLE_DISPLAY_STATE = GUID(0x6FE69556, 0x704A, 0x47A0,
                                  (ctypes.c_ubyte * 8)(0x8F, 0x24, 0xC2, 0x8D, 0x93, 0x6F, 0xDA, 0x47))


class POWERBROADCAST_SETTING(ctypes.Structure):
    _fields_ = [("PowerSetting", GUID), ("DataLength", wintypes.DWORD), ("Data", wintypes.DWORD)]


LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE),
                ("hbrBackground", wintypes.HBRUSH), ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR)]


def _api():
    u = ctypes.WinDLL("user32", use_last_error=True)
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    w = ctypes.WinDLL("wtsapi32", use_last_error=True)
    u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.DefWindowProcW.restype = LRESULT
    u.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    u.RegisterClassW.restype = wintypes.ATOM
    u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    u.CreateWindowExW.restype = wintypes.HWND
    u.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    u.GetMessageW.restype = wintypes.BOOL
    u.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    u.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    u.DispatchMessageW.restype = LRESULT
    u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.DestroyWindow.argtypes = [wintypes.HWND]
    u.PostQuitMessage.argtypes = [ctypes.c_int]
    u.RegisterPowerSettingNotification.argtypes = [wintypes.HANDLE, ctypes.POINTER(GUID), wintypes.DWORD]
    u.RegisterPowerSettingNotification.restype = wintypes.HANDLE
    u.UnregisterPowerSettingNotification.argtypes = [wintypes.HANDLE]
    k.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    k.GetModuleHandleW.restype = wintypes.HMODULE
    w.WTSRegisterSessionNotification.argtypes = [wintypes.HWND, wintypes.DWORD]
    w.WTSRegisterSessionNotification.restype = wintypes.BOOL
    w.WTSUnRegisterSessionNotification.argtypes = [wintypes.HWND]
    return u, k, w


class SessionWatcher:
    """Calls on_lock(locked_or_display_off) and on_sleep(sleeping) from its own thread."""

    def __init__(self, on_lock, on_sleep):
        self.on_lock, self.on_sleep = on_lock, on_sleep
        self.locked = False
        self.display_off = False
        self.hwnd = None
        self._ready = threading.Event()
        self.thread = threading.Thread(target=self._run, name="winsys", daemon=True)
        self.thread.start()
        self._ready.wait(3)

    def _notify_lock(self):
        try:
            self.on_lock(self.locked or self.display_off)
        except Exception:  # noqa: BLE001
            pass

    def _run(self):
        try:
            u, k, w = _api()
        except OSError:
            self._ready.set()
            return

        def proc(hwnd, msg, wp, lp):
            try:
                if msg == WM_WTSSESSION_CHANGE:
                    if wp == WTS_SESSION_LOCK:
                        self.locked = True
                        self._notify_lock()
                    elif wp == WTS_SESSION_UNLOCK:
                        self.locked = False
                        self._notify_lock()
                elif msg == WM_POWERBROADCAST:
                    if wp == PBT_APMSUSPEND:
                        self.on_sleep(True)
                    elif wp in (PBT_APMRESUMESUSPEND, PBT_APMRESUMEAUTOMATIC):
                        self.on_sleep(False)
                    elif wp == PBT_POWERSETTINGCHANGE and lp:
                        s = ctypes.cast(lp, ctypes.POINTER(POWERBROADCAST_SETTING)).contents
                        self.display_off = s.Data == 0          # 0 off, 1 on, 2 dimmed
                        self._notify_lock()
                    return 1
                elif msg == WM_CLOSE:
                    u.DestroyWindow(hwnd)
                    return 0
                elif msg == WM_DESTROY:
                    u.PostQuitMessage(0)
                    return 0
            except Exception:  # noqa: BLE001
                pass
            return u.DefWindowProcW(hwnd, msg, wp, lp)

        self._proc = WNDPROC(proc)          # keep a reference: the callback must outlive the window
        hinst = k.GetModuleHandleW(None)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinst
        wc.lpszClassName = "AmbiluzSessionWatcher"
        u.RegisterClassW(ctypes.byref(wc))
        # A real (never shown) top-level window: message-only windows miss power broadcasts.
        hwnd = u.CreateWindowExW(0, wc.lpszClassName, "Ambiluz", 0, 0, 0, 0, 0, None, None, hinst, None)
        if not hwnd:
            self._ready.set()
            return
        self.hwnd = hwnd
        w.WTSRegisterSessionNotification(hwnd, NOTIFY_FOR_THIS_SESSION)
        hpower = u.RegisterPowerSettingNotification(hwnd, ctypes.byref(GUID_CONSOLE_DISPLAY_STATE), 0)
        self._ready.set()
        msg = wintypes.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u.TranslateMessage(ctypes.byref(msg))
            u.DispatchMessageW(ctypes.byref(msg))
        try:
            w.WTSUnRegisterSessionNotification(hwnd)
            if hpower:
                u.UnregisterPowerSettingNotification(hpower)
        except OSError:
            pass

    def close(self):
        if self.hwnd:
            try:
                u, _k, _w = _api()
                u.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
            except OSError:
                pass


# ------------------------------------------------------------------ misc
def set_app_id():
    """Own taskbar identity, so Windows shows the Ambiluz icon instead of Python's."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except (AttributeError, OSError):
        pass


def ui_language():
    """Two-letter code of the Windows display language, or None."""
    try:
        import locale
        lid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        name = locale.windows_locale.get(lid)
        return name[:2].lower() if name else None
    except (AttributeError, OSError):
        return None


def launcher_cmd():
    """Command line that starts the GUI without a console window."""
    scripts = os.path.dirname(sys.executable)
    gui = os.path.join(scripts, "ambiluz-gui.exe")
    if os.path.exists(gui):
        return f'"{gui}"'
    pyw = os.path.join(scripts, "pythonw.exe")
    if not os.path.exists(pyw):
        pyw = sys.executable
    pkg_parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = f"import sys; sys.path.insert(0, r'{pkg_parent}'); from ambiluz.__main__ import main; sys.exit(main())"
    return f'"{pyw}" -c "{code}"'


def set_autostart(on):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if on:
            cmd = f"{launcher_cmd()} --minimized"
            config_dir = os.environ.get("AMBILUZ_CONFIG_DIR")
            if config_dir:
                from subprocess import list2cmdline
                cmd += " " + list2cmdline(["--config-dir", os.path.abspath(config_dir)])
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(key, RUN_VALUE)
            except FileNotFoundError:
                pass


def get_autostart():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, RUN_VALUE)[0]
    except OSError:
        return None
