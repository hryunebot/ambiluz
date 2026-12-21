"""Pure matching and mocked Win32 calls only. Never inspect the live desktop."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ambiluz import browser_hint as hint

DEFAULT = "аниме, аніме, anime, ани, ani, ані"
HWND, HANDLE = 0x123456789, 0x23456789A


@pytest.mark.parametrize("title", [
    "АНИМЕ онлайн", "дивитися АНІМЕ", "AnimeList", "ani — серия 2",
    "Шоу (АНІ)", "📺 Ани!", "titanic · aNi", "ани-тур", "Anime4K",
])
def test_default_words(title):
    assert hint.matches(title, DEFAULT) is True


@pytest.mark.parametrize("title", [
    "Titanic", "animation", "Механика", "механізм", "ани2", "test_ani",
    "ani_", "пани", "ANI\u0305", None, "",
])
def test_no_partial_short_words(title):
    assert hint.matches(title, DEFAULT) is False


def test_custom_words_literal_unicode_and_limits():
    assert hint.matches("Show 42 | Straße", "  ,未使用, STRASSE  ,  ")
    assert hint.matches("cafe\u0301 show", "CAFÉ SHOW")
    assert hint.matches("🖥️ [TV]", "кино, tv")
    assert not hint.matches("TVbox", "tv")
    assert hint.matches("猫 ・ второй", "猫")
    assert not hint.matches("猫屋", "猫")
    assert not hint.matches("anime", ".*, [a-z]+, ^anime$, (an.*)")
    assert hint.matches("site [a-z]+ show", "[a-z]+")
    assert hint.matches("x"*512, "X"*512)
    assert not hint.matches("x"*513, "X"*513)
    for invalid in (None, "", [], " , , ", 3):
        assert not hint.matches("anime", invalid)


@pytest.fixture
def win(monkeypatch):
    state = SimpleNamespace(
        pid=43, tid=44, title="Anime episode", image=r"C:\Apps\Chrome.exe",
        window_class="Chrome_WidgetWin_1", events=[],
    )
    api = Mock(spec=["GetForegroundWindow", "IsWindowVisible", "IsIconic",
                     "GetWindowThreadProcessId", "GetClassNameW", "GetWindowTextW"])
    kernel = Mock(spec=["OpenProcess", "QueryFullProcessImageNameW", "CloseHandle"])
    monkeypatch.setattr(hint, "_user32", api)
    monkeypatch.setattr(hint, "_kernel32", kernel)
    state.api, state.kernel = api, kernel

    def owner(hwnd, pid):
        assert hwnd == HWND
        pid._obj.value = state.pid
        return state.tid

    def image(handle, flags, out, length):
        assert handle == HANDLE and flags == 0 and length._obj.value == len(out)
        state.events.append("process")
        out.value = state.image
        length._obj.value = len(state.image)
        return length._obj.value > 0

    def window_class(hwnd, out, size):
        assert hwnd == HWND and size == len(out)
        out.value = state.window_class
        return len(out.value)

    def caption(hwnd, out, size):
        assert hwnd == HWND and size == len(out)
        state.events.append("title")
        out.value = state.title[:size-1]
        return len(out.value)

    api.GetForegroundWindow.return_value = HWND
    api.IsWindowVisible.return_value = True
    api.IsIconic.return_value = False
    api.GetWindowThreadProcessId.side_effect = owner
    api.GetClassNameW.side_effect = window_class
    api.GetWindowTextW.side_effect = caption
    kernel.OpenProcess.return_value = HANDLE
    kernel.QueryFullProcessImageNameW.side_effect = image
    return state


@pytest.mark.parametrize("image,cls", [
    ("ChRoMe.exe", "Chrome_WidgetWin_1"), ("opera.exe", "Chrome_WidgetWin_1"),
    ("opera_gx.exe", "Chrome_WidgetWin_1"), ("msedge.exe", "Chrome_WidgetWin_1"),
    ("brave.exe", "Chrome_WidgetWin_1"), ("vivaldi.exe", "Chrome_WidgetWin_1"),
    (r"YandexBrowser\Application\browser.exe", "Chrome_WidgetWin_1"),
    ("firefox.exe", "MozillaWindowClass"), ("librewolf.exe", "MozillaWindowClass"),
])
def test_known_browser_only(win, image, cls):
    win.image = "C:\\Apps\\" + image
    win.window_class = cls
    assert hint.foreground_matches(HWND, DEFAULT) is True
    win.kernel.OpenProcess.assert_called_once_with(0x1000, False, win.pid)
    win.kernel.CloseHandle.assert_called_once_with(HANDLE)
    assert win.events == ["process", "title"]


@pytest.mark.parametrize("exe,cls", [
    ("electron.exe", "Chrome_WidgetWin_1"), ("notchrome.exe", "Chrome_WidgetWin_1"),
    ("browser.exe", "Chrome_WidgetWin_1"), ("msedgewebview2.exe", "Chrome_WidgetWin_1"),
    ("telegram.exe", "MozillaWindowClass"), ("chrome.exe", "#32770"),
    ("firefox.exe", "Chrome_WidgetWin_1"), ("chrome.exe", ""),
])
def test_reject_before_caption(win, exe, cls):
    win.image = "C:\\Apps\\" + exe
    win.window_class = cls
    assert not hint.foreground_matches(HWND, DEFAULT)
    win.api.GetWindowTextW.assert_not_called()
    win.kernel.CloseHandle.assert_called_once_with(HANDLE)


def test_no_keys_no_hwnd_and_inactive(win):
    for hwnd, words in ((HWND, " , "), (HWND, "x"*513), (None, DEFAULT), (0, DEFAULT)):
        assert not hint.foreground_matches(hwnd, words)
    assert not win.api.mock_calls and not win.kernel.mock_calls
    assert not hint.foreground_matches(HWND+1, DEFAULT)
    win.api.IsWindowVisible.return_value = False
    assert not hint.foreground_matches(HWND, DEFAULT)
    win.api.IsWindowVisible.return_value = True
    win.api.IsIconic.return_value = True
    assert not hint.foreground_matches(HWND, DEFAULT)
    win.api.IsIconic.return_value = False
    win.pid = 0
    assert not hint.foreground_matches(HWND, DEFAULT)
    win.kernel.OpenProcess.assert_not_called()
    win.api.GetWindowTextW.assert_not_called()


def test_process_denied_and_failure_cleanup(win):
    win.kernel.OpenProcess.return_value = None
    assert not hint.foreground_matches(HWND, DEFAULT)
    win.kernel.CloseHandle.assert_not_called()
    win.kernel.OpenProcess.return_value = HANDLE
    win.image = ""
    assert not hint.foreground_matches(HWND, DEFAULT)
    win.kernel.QueryFullProcessImageNameW.side_effect = OSError("denied")
    assert not hint.foreground_matches(HWND, DEFAULT)
    assert win.kernel.CloseHandle.call_count == 2
    win.api.GetWindowTextW.assert_not_called()


def test_focus_change_before_and_after_caption(win):
    win.api.GetForegroundWindow.side_effect = [HWND, HWND+1]
    assert not hint.foreground_matches(HWND, DEFAULT)
    win.api.GetWindowTextW.assert_not_called()
    win.api.GetForegroundWindow.side_effect = [HWND, HWND, HWND+1]
    assert not hint.foreground_matches(HWND, DEFAULT)
    win.api.GetWindowTextW.assert_called_once()
    assert win.kernel.CloseHandle.call_count == 2


def test_handle_reused(win):
    original = win.kernel.QueryFullProcessImageNameW.side_effect

    def switch(*args):
        win.pid += 1
        return original(*args)

    win.kernel.QueryFullProcessImageNameW.side_effect = switch
    assert not hint.foreground_matches(HWND, DEFAULT)
    win.api.GetWindowTextW.assert_not_called()
    win.kernel.CloseHandle.assert_called_once_with(HANDLE)


def test_no_cache_and_invalid_titles(win):
    assert hint.foreground_matches(HWND, DEFAULT)
    for title in ("another tab", "", "Anime " + "x"*2200):
        win.title = title
        assert not hint.foreground_matches(HWND, DEFAULT)
    win.api.GetWindowTextW.side_effect = OSError("closed")
    assert not hint.foreground_matches(HWND, DEFAULT)
    assert win.kernel.CloseHandle.call_count == 5
    assert win.api.GetWindowTextW.call_count == 5


@pytest.mark.parametrize("filename,cls,accepted", [
    ("OpErA.exe", "Chrome_WidgetWin_1", True),
    ("opera_gx.exe", "Chrome_WidgetWin_1", True),
    ("operagx.exe", "Chrome_WidgetWin_1", True),
    ("opera.exe", "#32770", False),
    ("opera.exe", "MozillaWindowClass", False),
    ("chrome.exe", "Chrome_WidgetWin_1", False),
    ("fakeopera.exe", "Chrome_WidgetWin_1", False),
])
def test_opera_owner_is_stricter_than_title_probe(win, filename, cls, accepted):
    from ambiluz.opera_address import opera_owner
    win.window_class = cls
    win.image = "C:\\Apps\\" + filename
    assert opera_owner(HWND) == ((win.pid, win.tid) if accepted else None)
    assert win.events == ["process"]
    win.kernel.CloseHandle.assert_called_once_with(HANDLE)
    win.api.GetForegroundWindow.return_value = HWND+1
    assert opera_owner(HWND) is None
    assert win.events == ["process"]
