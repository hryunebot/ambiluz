"""Ctrl+Alt+F8 tests use fake registration and process-local Qt events only."""

import ctypes
import sys
from ctypes import wintypes
from unittest.mock import Mock, call

import pytest
from shiboken6 import VoidPtr
from PySide6.QtCore import QByteArray, QCoreApplication, QThread

from ambiluz import blink_hotkey as hotkey

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows hotkey")


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture
def api(monkeypatch):
    fake = Mock()
    fake.RegisterHotKey.return_value = 1
    monkeypatch.setattr(hotkey, "_user32", lambda: fake)
    return fake


def _message(key=0x77, mods=3):
    msg = wintypes.MSG()
    msg.message = 0x0312
    msg.wParam = hotkey._ID
    msg.lParam = (key << 16) | mods
    return msg


@pytest.mark.parametrize("path", [b"windows_generic_MSG", b"windows_dispatcher_MSG"])
def test_mark_once_on_gui_thread_and_release(app, api, path):
    calls = []
    hook = hotkey.BlinkHotkey(app, lambda: calls.append(QThread.currentThread()))
    try:
        assert hook.registered and hook.shortcut == "Ctrl+Alt+F8"
        api.RegisterHotKey.assert_called_once_with(None, hotkey._ID, 0x4003, 0x77)
        msg = _message()
        # Match the zero-length wrapper supplied by the Windows Qt dispatcher.
        ptr = VoidPtr(ctypes.addressof(msg), 0, False)
        assert hook.nativeEventFilter(QByteArray(path), ptr) == (True, 0)
        assert not calls
        app.processEvents()
        assert calls == [app.thread()]
        # A second mark pending at shutdown should not reach a destroyed window.
        assert hook.nativeEventFilter(path, ctypes.addressof(msg)) == (True, 0)
    finally:
        hook.close()
        hook.close()
    app.processEvents()
    assert len(calls) == 1 and not hook.registered
    api.UnregisterHotKey.assert_called_once_with(None, hotkey._ID)
    assert hook.nativeEventFilter(path, ctypes.addressof(msg)) == (False, 0)


def test_ignore_unrelated_messages(app, api):
    callback = Mock()
    hook = hotkey.BlinkHotkey(app, callback)
    try:
        path = b"windows_dispatcher_MSG"
        msg = _message()
        assert hook.nativeEventFilter(path, 0) == (False, 0)
        assert hook.nativeEventFilter(b"other", ctypes.addressof(msg)) == (False, 0)
        for field, value in (("message", 0x100), ("wParam", hotkey._ID + 1), ("hWnd", 123),
                             ("lParam", 0x00770002), ("lParam", 0x00780003)):
            msg = _message()
            setattr(msg, field, value)
            assert hook.nativeEventFilter(path, ctypes.addressof(msg)) == (False, 0)
        app.processEvents()
        callback.assert_not_called()
    finally:
        hook.close()


@pytest.mark.parametrize("mods,label,attempts", [
    (7, "Ctrl+Alt+Shift+F8", 2),
    (6, "Ctrl+Shift+F8", 3),
])
def test_fallback_only_consumes_selected_shortcut(app, api, mods, label, attempts):
    callback = Mock()
    api.RegisterHotKey.side_effect = [0] * (attempts - 1) + [1]
    hook = hotkey.BlinkHotkey(app, callback)
    try:
        assert hook.registered and hook.shortcut == label
        assert api.RegisterHotKey.call_args_list == [
            call(None, hotkey._ID, 0x4000 | value, 0x77) for value in (3, 7, 6)[:attempts]
        ]
        for candidate in (3, 7, 6):
            msg = _message(mods=candidate)
            assert hook.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(msg)) == (candidate == mods, 0)
        app.processEvents()
        callback.assert_called_once_with()
    finally:
        hook.close()
    assert not hook.registered and hook.shortcut is None
    api.UnregisterHotKey.assert_called_once_with(None, hotkey._ID)


def test_busy_keeps_other_registration_intact(app, api):
    api.RegisterHotKey.return_value = 0
    hook = hotkey.BlinkHotkey(app, Mock())
    assert not hook.registered and hook.shortcut is None
    assert api.RegisterHotKey.call_count == 3
    hook.close()
    api.UnregisterHotKey.assert_not_called()


def test_shutdown_cleans_up_without_affecting_the_test_runner(app, api):
    qt = Mock()
    qt.thread.return_value = app.thread()
    hook = hotkey.BlinkHotkey(qt, Mock())
    qt.installNativeEventFilter.assert_called_once_with(hook)
    qt.aboutToQuit.connect.assert_called_once_with(hook.close)
    qt.aboutToQuit.connect.call_args.args[0]()
    assert not hook.registered
    api.UnregisterHotKey.assert_called_once_with(None, hotkey._ID)
    qt.removeNativeEventFilter.assert_called_once_with(hook)
