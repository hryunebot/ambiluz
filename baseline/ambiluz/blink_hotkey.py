"""Register one available Windows shortcut for marking a visible blink."""

import ctypes
import sys
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QThread, QTimer

_WM_HOTKEY = 0x0312
_ID = 0x414D
_VK_F8 = 0x77
_MOD_ALT = 0x0001
_MOD_CONTROL = 0x0002
_MOD_SHIFT = 0x0004
_MOD_NOREPEAT = 0x4000
_SHORTCUTS = (
    (_MOD_CONTROL | _MOD_ALT, "Ctrl+Alt+F8"),
    (_MOD_CONTROL | _MOD_ALT | _MOD_SHIFT, "Ctrl+Alt+Shift+F8"),
    (_MOD_CONTROL | _MOD_SHIFT, "Ctrl+Shift+F8"),
)


def _user32():
    api = ctypes.WinDLL("user32", use_last_error=True)
    api.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    api.RegisterHotKey.restype = wintypes.BOOL
    api.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    api.UnregisterHotKey.restype = wintypes.BOOL
    return api


class BlinkHotkey(QAbstractNativeEventFilter):
    """Keep this object alive and register/close it on the Qt GUI thread."""

    def __init__(self, app, callback):
        super().__init__()
        self.registered = False
        self.shortcut = None
        self._app = app
        self._callback = callback
        if sys.platform != "win32" or QThread.currentThread() != app.thread():
            return

        # A null HWND delivers WM_HOTKEY to this thread even with no visible window.
        try:
            self._api = _user32()
            for modifiers, label in _SHORTCUTS:
                if self._api.RegisterHotKey(None, _ID, modifiers | _MOD_NOREPEAT, _VK_F8):
                    self._modifiers = modifiers
                    self.shortcut = label
                    break
            else:
                return
        except OSError:
            return

        self.registered = True
        try:
            app.installNativeEventFilter(self)
            app.aboutToQuit.connect(self.close)
        except Exception:
            self.close()
            raise

    def nativeEventFilter(self, eventType, message):
        # Qt's Windows dispatcher can route thread messages through either path.
        if not self.registered or eventType not in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            return False, 0
        # PySide can pass a non-null Shiboken.VoidPtr with a length of zero.
        address = int(message) if message is not None else 0
        if not address:
            return False, 0
        msg = wintypes.MSG.from_address(address)
        if (msg.message != _WM_HOTKEY or msg.wParam != _ID or msg.hWnd
                or (msg.lParam & ~_MOD_NOREPEAT) != (_VK_F8 << 16 | self._modifiers)):
            return False, 0

        # Leave the native filter before invoking UI code. Qt runs this timer
        # on the registering thread. A queued request is ignored after close().
        QTimer.singleShot(0, self._dispatch)
        return True, 0

    def _dispatch(self):
        if self.registered:
            self._callback()

    def close(self):
        if not self.registered:
            return
        self.registered = False
        self.shortcut = None
        self._api.UnregisterHotKey(None, _ID)
        self._app.removeNativeEventFilter(self)
        self._callback = None
