"""Exercise the real guard controls without a screen, login entry or serial port."""

import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("language", ["en", "ru", "uk", "es", "fr", "ja", "zh"])
def test_guard_strings(language, monkeypatch):
    from ambiluz import i18n
    from ambiluz.guard_labels import LABELS, label

    assert language in i18n.LANGUAGES
    assert LABELS[language].keys() == LABELS["en"].keys()
    monkeypatch.setattr(i18n, "current", language)
    for key, value in LABELS[language].items():
        assert value.strip() and label(key) == value
    monkeypatch.setattr(i18n, "current", "unknown")
    assert label("mark") == LABELS["en"]["mark"]


def test_guard_window():
    # The Windows shortcut tests can already own a non-graphical QCoreApplication.
    # A fresh Qt process keeps both suites independent of test order.
    pytest.importorskip("PySide6")
    result = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve())],
        cwd=ROOT, env=dict(os.environ, QT_QPA_PLATFORM="offscreen"),
        capture_output=True, encoding="utf8", errors="replace", timeout=45,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _exercise_window():
    sys.path.insert(0, str(ROOT))
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QPoint
    from ambiluz import gui, i18n
    from ambiluz.capture import ScreenCapture
    from ambiluz.config import Config
    from ambiluz.device import SerialDevice
    from ambiluz.engine import Engine
    from ambiluz.guard_labels import label

    app = QApplication([])
    assert app.platformName() == "offscreen"
    app.setStyle("Fusion")
    app.setPalette(gui.dark_palette())
    app.setStyleSheet(gui.STYLE)
    Engine._subscribe_power_events = lambda self: None
    Engine._ensure_device = lambda self, now: None
    SerialDevice.open = Mock(side_effect=AssertionError("serial access"))
    ScreenCapture.start = Mock(side_effect=AssertionError("screen access"))
    gui.list_ports = gui.list_sources = lambda: []
    gui.set_autostart = Mock()
    gui.QDesktopServices = Mock()
    gui.QSystemTrayIcon = Mock(MessageIcon=gui.QSystemTrayIcon.MessageIcon)
    gui.QSystemTrayIcon.isSystemTrayAvailable.return_value = True

    for language in i18n.LANGUAGES:
        i18n.set_lang(language)
        cfg = Config(str(ROOT / "tests/synthetic-ska134.json"))
        cfg.save = Mock(side_effect=AssertionError("config write"))
        engine = Engine(cfg)
        output = ROOT / "fake-folder" / "blink-20261221-test.json"
        engine.save_blink = Mock(return_value=output)
        win = gui.MainWindow(cfg, engine, lambda: None)
        win.sidebar.setCurrentRow(win.pages["settings"])
        win.show()
        app.processEvents()
        assert win.blink_action in win._tray_menu.actions()
        assert win.blink_button.text() == label("mark")
        assert win.settings_guard.text() == label("protect")
        assert cfg["sync_smooth_enabled"] and cfg["sync_protection"]
        win.settings_guard.click()
        assert not cfg["sync_protection"] and not win.sync_guard.isChecked()
        assert cfg["sync_smooth_enabled"]
        win.sync_guard.click()
        assert cfg["sync_protection"] and win.settings_guard.isChecked()
        win.smooth_check.click()
        assert not win.settings_guard.isEnabled() and not win.sync_guard.isEnabled()
        assert cfg["sync_protection"] and label("needs") == win.guard_hint.text()
        win.smooth_check.click()
        assert win.settings_guard.isEnabled() and win.settings_guard.isChecked()

        assert set(win.guard_values) == {
            "dip_holds", "white_holds", "held", "focus_ticks",
            "left_events", "upper_events", "right_events", "bottom_events",
        }
        for i, key in enumerate(win.guard_values):
            engine.diag[key] = i + 12345
        win._tick()
        for key, widget in win.guard_values.items():
            assert widget.text() == str(engine.diag[key])
        win.set_blink_hotkey(True, "Ctrl+Alt+Shift+F8")
        assert "Ctrl+Alt+Shift+F8" in win.blink_hint.text()
        assert "Ctrl+Alt+Shift+F8" in win.blink_action.text()
        assert label("privacy") in win.blink_hint.text()
        win.set_blink_hotkey(False, None)
        assert label("unavailable") in win.blink_hint.text()
        assert "F8" not in win.blink_action.text()
        engine.save_blink.assert_not_called()

        win.blink_button.click()
        engine.save_blink.assert_called_once_with()
        win._tick()
        assert output.name in win.status.currentMessage()
        assert win.blink_folder.isVisible() and str(output) == win.blink_result.toolTip()
        assert win.tray.showMessage.called
        win.blink_folder.click()
        assert gui.QDesktopServices.openUrl.call_args.args[0].toLocalFile() == output.parent.as_posix()
        gui.QDesktopServices.openUrl.return_value = False
        win.blink_folder.click()
        assert win.blink_result.text() == label("folder_error")
        gui.QDesktopServices.openUrl.return_value = True

        app.processEvents()
        area = win.stack.currentWidget()
        for widget in [win.settings_guard, *win.guard_values.values(), win.blink_button, win.blink_folder]:
            position = widget.mapTo(area.viewport(), QPoint(0, 0))
            assert position.x() + widget.width() <= area.viewport().width(), language
            assert widget.height() >= widget.minimumSizeHint().height(), language
        for exc, message in [(ValueError(), "empty"), (OSError(), "failed")]:
            engine.save_blink.side_effect = exc
            win.blink_action.trigger()
            assert label(message) == win.blink_result.text()
            assert not win.blink_folder.isVisible() and not win.blink_result.toolTip()
        assert engine.save_blink.call_count == 3
        win.tray = None
        win.mark_blink()
        assert label("failed") == win.status.currentMessage()
        win.close()
        win.deleteLater()
        app.processEvents()
    SerialDevice.open.assert_not_called()
    ScreenCapture.start.assert_not_called()


if __name__ == "__main__":
    _exercise_window()
