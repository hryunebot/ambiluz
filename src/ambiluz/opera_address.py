"""Read only the visible address field of a verified foreground Opera window.

No keyboard simulation, URL parser cache, browser files, DOM, network, or logs.
The public result contains the selected effect and a fixed source label only.
"""
import os
import time
from functools import cache
from . import browser_hint as win
from .site_policy import decide
from .site_rules import address_host

_EDIT, _TOOLBAR, _DOCUMENT = 50004, 50021, 50030
_VALUE = 30045
# Traverse only native container controls. Never enumerate the web document,
# tabs, suggestions, lists, sidebar buttons, menus or browser content.
_CONTAINERS = {50025, 50026, 50032, 50033, _TOOLBAR}  # custom, group, window, pane
_FIELDTYPES = {"omniboxviewviews", "omniboxview", "addressbarinput", "addressfield"}
_FIELDIDS = {"addresseditbox", "addressbar", "omnibox", "addressfield"}
_LABELS = {"address and search bar", "address bar", "address field",
           "адресная строка и строка поиска", "адресная строка",
           "адресний рядок і рядок пошуку", "адресний рядок і пошук", "адресний рядок"}


def opera_owner(hwnd):
    if not hwnd or win._user32 is None:
        return None
    try:
        owner = win._active_owner(hwnd)
        if not owner:
            return None
        handle = win._kernel32.OpenProcess(win._QUERY_LIMITED, False, owner[0])
        if not handle:
            return None
        try:
            if win._browser(hwnd, handle, opera_only=True) and win._active_owner(hwnd) == owner:
                return owner
        finally:
            win._kernel32.CloseHandle(handle)
    except Exception:
        pass
    return None


def _find_field(root, walker, pid, valid):
    """Use only native structure and the label of an edit inside a toolbar."""
    deadline = time.monotonic() + .55
    budget = 180

    def visit(parent, depth, toolbar):
        nonlocal budget
        if depth > 16 or not valid() or time.monotonic() > deadline:
            return None
        child = walker.GetFirstChildElement(parent)
        while child and budget > 0 and time.monotonic() <= deadline:
            budget -= 1
            kind = child.CurrentControlType
            if kind != _DOCUMENT and kind in _CONTAINERS | {_EDIT}:
                if not valid():
                    return None
                cls = (child.CurrentClassName or "").casefold()
                if (cls not in {"chrome_renderwidgethosthwnd", "webview", "webcontentsview"}
                        and child.CurrentProcessId == pid):
                    if kind == _EDIT:
                        if cls in _FIELDTYPES or (toolbar and (
                                (child.CurrentAutomationId or "").casefold() in _FIELDIDS
                                or (child.CurrentName or "").casefold() in _LABELS)):
                            return child
                    else:
                        found = visit(child, depth+1, toolbar or kind == _TOOLBAR)
                        if found:
                            return found
            child = walker.GetNextSiblingElement(child)
        return None

    return visit(root, 0, False)


def _read_field(ui, hwnd, owner, valid):
    if not valid():
        return None
    root = ui.ElementFromHandle(hwnd)
    if not root or root.CurrentProcessId != owner[0]:
        return None
    field = _find_field(root, ui.ControlViewWalker, owner[0], valid)
    if not field or not valid() or field.CurrentIsOffscreen or not field.CurrentIsEnabled:
        return None
    if field.CurrentHasKeyboardFocus or field.CurrentIsPassword:
        return ""  # typing / no committed host: do not substitute a title
    if not valid():
        return None
    host = address_host(field.GetCurrentPropertyValue(_VALUE))
    if not valid() or field.CurrentHasKeyboardFocus or field.CurrentIsOffscreen:
        return ""
    # An internal or malformed address is never a positive title match.
    return host or ""


@cache
def _system_api():
    """Only the Windows type definitions are cached, never a window or text."""
    import comtypes.client as cc
    directory = cc.gen_dir
    try:
        cc.gen_dir = None
        return cc.GetModule(os.path.join(os.environ["WINDIR"], "System32", "UIAutomationCore.dll"))
    finally:
        cc.gen_dir = directory


def _address(hwnd, owner, valid):
    import comtypes
    import comtypes.client as cc
    # The first comtypes import sets up its own apartment. Explicitly balance
    # our own initialization on later worker threads as well.
    initialized = False
    try:
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
            initialized = True
        except OSError as exc:
            if getattr(exc, "winerror", None) != -2147417850:  # RPC_E_CHANGED_MODE
                raise
        api = _system_api()
        if not valid():
            return None
        ui = cc.CreateObject(api.CUIAutomation8, interface=api.IUIAutomation2)
        try:
            ui.ConnectionTimeout = 350
            ui.TransactionTimeout = 350
            return _read_field(ui, hwnd, owner, valid)
        finally:
            del ui
    finally:
        if initialized:
            comtypes.CoUninitialize()


def read_choice(hwnd, rules, words, fallback, permitted):
    """Only for Auto. A title is never used to infer a domain."""
    unavailable = "edges", "unavailable"
    if not permitted():
        return unavailable
    owner = opera_owner(hwnd)
    if owner:
        def valid():
            return permitted() and win._active_owner(hwnd) == owner
        try:
            host = _address(hwnd, owner, valid)
            if not valid():
                return unavailable
            if host == "":
                return unavailable
            if host is not None:
                return decide(host, rules)
        except Exception:
            # Do not expose COM exceptions. A provider might include a value.
            if not valid():
                return unavailable
    if fallback is True and win._has_keys(words) and permitted():
        match = win.foreground_result(hwnd, words, permitted)
        if match is not None and permitted():
            return decide(None, rules, match, True)
    return unavailable
