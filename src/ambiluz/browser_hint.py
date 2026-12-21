"""Transient hint for the foreground browser. No title/path cache or logging."""

import ctypes
from ctypes import wintypes
import ntpath
import sys
import unicodedata

_QUERY_LIMITED = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
_CHROMIUM = frozenset({
    "chrome.exe", "chromium.exe", "msedge.exe", "opera.exe", "opera_gx.exe",
    "operagx.exe", "brave.exe", "vivaldi.exe", "thorium.exe", "slimjet.exe",
    "avastbrowser.exe", "avgbrowser.exe",
})
_GECKO = frozenset({
    "firefox.exe", "waterfox.exe", "librewolf.exe", "floorp.exe", "palemoon.exe",
    "basilisk.exe",
})

_user32 = _kernel32 = None
if sys.platform == "win32":
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    for _func in (_user32.IsWindowVisible, _user32.IsIconic):
        _func.argtypes = [wintypes.HWND]
        _func.restype = wintypes.BOOL
    for _func in (_user32.GetClassNameW, _user32.GetWindowTextW):
        _func.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        _func.restype = ctypes.c_int
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    _kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL


def _has_keys(keywords):
    return (isinstance(keywords, str) and 0 < len(keywords) <= 512
            and any(part.strip() for part in keywords.split(",")))


def _word(char):
    return char == "_" or char.isalnum() or unicodedata.category(char).startswith("M")


def matches(title, keywords):
    """Match literal comma-separated terms. Short terms need two word boundaries."""
    if not isinstance(title, str) or not title or not _has_keys(keywords):
        return False
    text = unicodedata.normalize("NFC", title).casefold()
    for part in keywords.split(","):
        key = unicodedata.normalize("NFC", part.strip())
        if not key:
            continue
        token = key.casefold()
        if len(key) > 3:
            if token in text:
                return True
            continue
        pos = text.find(token)
        while pos != -1:
            end = pos + len(token)
            if ((not pos or not _word(text[pos-1]))
                    and (end == len(text) or not _word(text[end]))):
                return True
            pos = text.find(token, pos+1)
    return False


def _active_owner(hwnd):
    if (_user32.GetForegroundWindow() != hwnd or not _user32.IsWindowVisible(hwnd)
            or _user32.IsIconic(hwnd)):
        return None
    pid = wintypes.DWORD()
    tid = _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return (pid.value, tid) if tid and pid.value else None


def _browser(hwnd, handle, *, opera_only=False):
    path = ctypes.create_unicode_buffer(4096)
    length = wintypes.DWORD(len(path))
    if not _kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(length)):
        return False
    # Check both identity and window type. Electron shares Chromium's class,
    # and a real browser can own unrelated native dialogs, e.g. a file picker.
    image = path.value.casefold()
    exe = ntpath.basename(image)
    name = ctypes.create_unicode_buffer(128)
    if not _user32.GetClassNameW(hwnd, name, len(name)):
        return False
    if opera_only:
        return (name.value == "Chrome_WidgetWin_1" and
                exe in {"opera.exe", "opera_gx.exe", "operagx.exe"})
    if name.value == "MozillaWindowClass":
        return exe in _GECKO
    if name.value != "Chrome_WidgetWin_1":
        return False
    return exe in _CHROMIUM or image.endswith(r"\yandexbrowser\application\browser.exe")


def foreground_result(hwnd, keywords, permitted=lambda: True):
    """Inspect a single foreground HWND only. None denotes no reliable title."""
    if not hwnd or not _has_keys(keywords) or _user32 is None or _kernel32 is None:
        return None
    try:
        owner = _active_owner(hwnd)
        if not owner:
            return None
        handle = _kernel32.OpenProcess(_QUERY_LIMITED, False, owner[0])
        if not handle:
            return None
        try:
            if not _browser(hwnd, handle) or _active_owner(hwnd) != owner or not permitted():
                return None
            title = ctypes.create_unicode_buffer(2048)
            count = _user32.GetWindowTextW(hwnd, title, len(title))
            # Discard truncated captions (a partial word could be a false match)
            # and samples straddling a focus or owner change.
            if not 0 < count < len(title)-1 or _active_owner(hwnd) != owner or not permitted():
                return None
            return matches(title.value, keywords)
        finally:
            _kernel32.CloseHandle(handle)
    except (OSError, ValueError, TypeError, OverflowError, ctypes.ArgumentError):
        return None


def foreground_matches(hwnd, keywords):
    return foreground_result(hwnd, keywords) is True
