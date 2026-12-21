"""No native calls. Browser chrome, document and iframe are synthetic."""
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from ambiluz import opera_address as op


class Node:
    def __init__(self, kind, *children, cls="", value="", pid=7, name="", auto_id=""):
        self.CurrentControlType = kind
        self.CurrentClassName = cls
        self.CurrentProcessId = pid
        self.CurrentName = name
        self.CurrentAutomationId = auto_id
        self.CurrentHasKeyboardFocus = self.CurrentIsOffscreen = self.CurrentIsPassword = False
        self.CurrentIsEnabled = True
        self.GetCurrentPropertyValue = Mock(return_value=value)
        self.children = list(children)
        self.sibling = None
        for a, b in zip(children, children[1:]):
            a.sibling = b


class Walker:
    def __init__(self):
        self.visited = []

    def GetFirstChildElement(self, parent):
        self.visited.append(parent)
        return parent.children[0] if parent.children else None

    def GetNextSiblingElement(self, child):
        return child.sibling


@pytest.fixture
def browser(monkeypatch):
    frame = Node(50004, cls="OmniboxViewViews", value="kodik.example/frame")
    document = Node(50030, Node(50021, frame))
    sidebar = Node(50004, name="Address and search bar", value="animevost.org")
    tabs = Node(50018, Node(50004, cls="OmniboxViewViews", value="anitube.in.ua"))
    web = Node(50033, frame, cls="Chrome_RenderWidgetHostHWND")
    field = Node(50004, cls="OmniboxViewViews", value="https://old.yummyani.me/video?opaque=1")
    root = Node(50032, document, web, sidebar, tabs, Node(50033, Node(50021, Node(50026, field))))
    ui = SimpleNamespace(ElementFromHandle=Mock(return_value=root), ControlViewWalker=Walker())
    title = Mock(return_value=True)
    address = Mock(side_effect=lambda *args: op._read_field(ui, *args))
    monkeypatch.setattr(op, "_address", address)
    monkeypatch.setattr(op, "opera_owner", lambda hwnd: (7, 9))
    monkeypatch.setattr(op.win, "_active_owner", lambda hwnd: (7, 9))
    monkeypatch.setattr(op.win, "foreground_result", title)
    b = SimpleNamespace(**locals())
    yield b
    for node in (document, tabs, web):
        assert node not in ui.ControlViewWalker.visited
    for node in (frame, sidebar, tabs.children[0]):
        node.GetCurrentPropertyValue.assert_not_called()


def check(fallback=True, allowed=True, rules=None):
    return op.read_choice(123, rules or {}, "anime", fallback, lambda: allowed)


@pytest.mark.parametrize("site,expected", [
    ("https://old.yummy-ani.me/watch?q=filmix.gg", ("anime", "site")),
    ("www.anitube.in.ua", ("anime", "site")), ("anihub.in.ua/abc", ("anime", "site")),
    ("filmix.me/аниме", ("edges", "site")), ("https://hdrezka.ag", ("edges", "site")),
    ("animevost.org.example", ("edges", "unknown")), ("watch.example", ("edges", "unknown")),
    ("opera://startpage", ("edges", "unavailable")), ("", ("edges", "unavailable")),
    ("filmix.gg@anitube.in.ua", ("edges", "unavailable")),
])
def test_address_beats_title_and_common_iframe(browser,site,expected):
    browser.field.GetCurrentPropertyValue.return_value = site
    assert check() == expected
    browser.title.assert_not_called()
    browser.field.GetCurrentPropertyValue.assert_called_once_with(30045)


def test_same_nested_player_different_effects(browser):
    for name,mode in (("animevost.org", "anime"), ("filmix.gg", "edges")):
        browser.field.GetCurrentPropertyValue.return_value = name
        assert check() == (mode, "site")
    assert check(rules={"filmix.gg":"anime"}) == ("anime", "site")
    browser.title.assert_not_called()


@pytest.mark.parametrize("prop,value", [("CurrentIsOffscreen",True),
    ("CurrentHasKeyboardFocus",True), ("CurrentIsPassword",True), ("CurrentIsEnabled",False),
    ("CurrentProcessId",8), ("CurrentClassName","search"), ("CurrentControlType",50030)])
def test_ineligible_edits_never_read(browser,prop,value):
    setattr(browser.field,prop,value)
    assert check(False) == ("edges", "unavailable")
    browser.field.GetCurrentPropertyValue.assert_not_called()
    browser.title.assert_not_called()


def test_explicit_fallback_only(browser):
    browser.field.CurrentIsOffscreen = True
    assert check(False) == ("edges", "unavailable")
    assert check() == ("anime", "title")
    assert browser.title.call_count == 1 and browser.title.call_args.args[:2] == (123, "anime")
    browser.title.reset_mock()
    browser.field.CurrentIsOffscreen = False
    browser.field.CurrentHasKeyboardFocus = True
    assert check() == ("edges", "unavailable")
    browser.title.assert_not_called()


@pytest.mark.parametrize("prop,value", [("CurrentName","Адресная строка"),
    ("CurrentName","Адресний рядок"), ("CurrentAutomationId","addressEditBox")])
def test_native_toolbar_names(browser,prop,value):
    browser.field.CurrentClassName = "Textfield"
    setattr(browser.field,prop,value)
    assert check(False) == ("anime", "site")


def test_no_foreground_or_permission(browser,monkeypatch):
    assert check(allowed=False) == ("edges", "unavailable")
    browser.address.assert_not_called()
    monkeypatch.setattr(op.win,"_active_owner",lambda _:None)
    assert check() == ("edges", "unavailable")
    browser.field.GetCurrentPropertyValue.assert_not_called()
    browser.title.assert_not_called()


def test_focus_lost_during_read(browser,monkeypatch):
    def lose_focus(_):
        monkeypatch.setattr(op.win,"_active_owner",lambda _:None)
        return "animevost.org"
    browser.field.GetCurrentPropertyValue.side_effect = lose_focus
    assert check() == ("edges","unavailable")
    browser.title.assert_not_called()


def test_no_value_in_error_output(browser, capsys, caplog):
    browser.field.GetCurrentPropertyValue.side_effect = RuntimeError("example.com/?never-log-this")
    assert check(False) == ("edges", "unavailable")
    assert not caplog.text and capsys.readouterr() == ("", "")


def test_no_access_in_other_browser(browser, monkeypatch):
    monkeypatch.setattr(op, "opera_owner", lambda _:None)
    assert check(False) == ("edges","unavailable")
    browser.address.assert_not_called()
    browser.title.assert_not_called()


def test_missing_title_is_not_a_title_decision(browser):
    browser.field.CurrentIsOffscreen = True
    browser.title.return_value = None
    assert check() == ("edges", "unavailable")
