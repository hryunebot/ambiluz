"""Run Studio's real widgets and menu actions in a process with no device or screen."""

from copy import deepcopy
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_studio_window():
    pytest.importorskip("PySide6")
    result = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve())],
        cwd=ROOT, env=dict(os.environ, QT_QPA_PLATFORM="offscreen"),
        capture_output=True, encoding="utf8", errors="replace", timeout=45,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _exercise():
    sys.path.insert(0, str(ROOT))
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QApplication
    from ambiluz import gui, i18n, capture, studio_panel
    from ambiluz.config import Config
    from ambiluz.engine import Engine
    from ambiluz.device import SerialDevice
    from ambiluz.studio_panel import label, wire_ranges

    app = QApplication([])
    assert app.platformName() == "offscreen"
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    app.setPalette(gui.dark_palette())
    app.setStyleSheet(gui.STYLE)
    gui.list_sources = Mock(return_value=[])
    gui.list_ports = Mock(return_value=[])
    gui.QSystemTrayIcon = Mock(MessageIcon=gui.QSystemTrayIcon.MessageIcon)
    gui.QSystemTrayIcon.isSystemTrayAvailable.return_value = True
    capture.ScreenCapture.start = Mock(side_effect=AssertionError("No desktop capture"))
    SerialDevice.open = Mock(side_effect=AssertionError("No serial access"))
    capture.monitors = Mock(side_effect=AssertionError("No actual displays"))
    capture.window_choices = Mock(side_effect=AssertionError("No actual windows"))
    Engine._subscribe_power_events = lambda self: None
    assert not hasattr(gui, "set_autostart")
    assert wire_ranges([10, 2, 2, 1, 4, 5, 6]) == "1–2, 4–6, 10"

    def create(lang, demo=True, check=False):
        i18n.set_lang(lang)
        cfg = Config(str(ROOT / "tests/synthetic-ska134.json"))
        cfg.save = Mock()
        engine = Engine(cfg, demo=demo)
        engine.self_check = check
        engine.metrics.snapshot = Mock(return_value=dict(
            capture_fps=29.9, send_fps=28.5, dropped=47, duplicates=35, overruns=45,
            changed=[23, 3, 4, 5, 47, 48, 50, 73, 93], p50_ms=12.6, p95_ms=22.8,
        ))
        engine.diag["reconnects"] = 3
        before = deepcopy(cfg.data)
        win = gui.MainWindow(cfg, engine, lambda: None)
        win.resize(1060, 650)
        win.show()
        app.processEvents()
        win._tick()
        assert win.windowTitle().startswith("Ambiluz Prism")
        assert cfg.data == before and not cfg.save.called
        assert win.sidebar.currentItem().data(Qt.UserRole) == "studio"
        assert win.act_pause in win._tray_menu.actions()
        return win

    for lang in ("ru", "uk", "en", "fr"):
        win = create(lang)
        s = win.studio
        cfg, e = win.cfg, win.engine
        assert s.demo_hint.isVisible() and label("demo") in win.windowTitle()
        assert not win.capture_panel.chooser.isEnabled()
        assert not win.capture_panel.reload.isEnabled()
        assert not win.capture_panel.apply_button.isEnabled()
        assert not win.output_panel.kind.isEnabled()
        win.set_blink_hotkey(True, "Ctrl+Alt+F8")
        assert "F8" not in win.blink_action.text() and "F8" not in win.blink_hint.text()
        assert not win.blink_button.isEnabled() and not win.blink_action.isEnabled()
        e.save_blink = Mock(side_effect=AssertionError("Demo cannot create reports"))
        win.mark_blink()
        e.save_blink.assert_not_called()
        assert s.wizard_button.isEnabled()
        preview = studio_panel.Wizard(cfg, e)
        assert not preview.monitor.isEnabled() and "DEMO" in preview.monitor.currentText()
        preview.deleteLater()
        output = cfg["output_type"]
        before = deepcopy(cfg.data)
        s.pause_button.click()
        assert e.paused and win.act_pause.isChecked()
        assert win.act_pause.text() == label("resume")
        win._tick()
        assert label("paused") in win.status.currentMessage()
        win.act_pause.trigger()
        assert not e.paused and not s.pause_button.isChecked()
        assert cfg.data == before
        # Exercise the real menu actions and the shortcut in Profiles.
        from unittest.mock import patch
        with patch("ambiluz.video_dialog.launch_video") as launch:
            win.profiles_panel.video_button.click()
            launch.assert_called_once()
            assert launch.call_args.args[:3] == (cfg, e, win)
            from ambiluz.video_labels import tr
            from PySide6.QtTest import QTest
            assert win.video_button is win.profiles_panel.video_button
            assert win.video_button.text().strip() == tr("title")
            assert win.act_video in win._tray_menu.actions()
            assert win.act_video.text() == tr("entry")
            assert not win.video_button.icon().pixmap(20, 20).isNull()
            for page in win.pages:
                # Selecting a lighting mode by click would enable output.
                win._select_mode_row(page)
                app.processEvents()
                for button in (win.video_button, win.manual_button):
                    assert button.isVisible()
                    assert button.visibleRegion().boundingRect() == button.rect()
                    assert button.width() >= button.sizeHint().width()
                assert win.video_button.mapTo(win, win.video_button.rect().center()).y() < 200
            assert win.settings_video.isVisible()
            QTest.mouseClick(win.settings_video, Qt.LeftButton)
            assert launch.call_count == 2
            win._select_mode_row("studio")
            win.hide()
            win.act_video.trigger()
            app.processEvents()
            assert win.isVisible() and launch.call_count == 3
            assert not cfg.save.called and cfg.data == before
        # A real modal launch and cancellation must not run the strip sequence.
        from ambiluz.video_dialog import VideoDialog
        seen = []
        def close_guide():
            dialog = app.activeModalWidget()
            if dialog is not None:
                seen.append((isinstance(dialog, VideoDialog), dialog.windowTitle()))
                dialog.reject()
        QTimer.singleShot(120, close_guide)
        QTest.mouseClick(win.video_button, Qt.LeftButton)
        assert seen and seen[0][0] and tr("title") in seen[0][1]
        assert e.test is None and not cfg.save.called and cfg.data == before
        # The sampling buttons stay in place while Auto reveals an extra action.
        from PySide6.QtCore import QPoint
        panel = win.profiles_panel
        left = panel.edges_button.mapTo(panel.sampling_bar, QPoint(0, 0)).x()
        for index in range(s.tabs.count()):
            assert not s.tabs.tabIcon(index).pixmap(17, 17).isNull()
        for choice in ("anime", "auto", "edges"):
            win.sampling_actions[choice].trigger()
            app.processEvents()
            assert cfg["sync_sampling"] == choice and win.sampling_actions[choice].isChecked()
            assert abs(panel.edges_button.mapTo(panel.sampling_bar, QPoint(0, 0)).x() - left) <= 1
            assert e.test is None and e.dev is None
        assert cfg.data == before
        s.profiles.combo.setCurrentIndex(s.profiles.combo.findData("games"))
        assert not cfg["sync_protection"] and not win.settings_guard.isChecked()
        assert cfg["output_type"] == output and cfg["power"] == before["power"]
        assert win.stack.currentIndex() == win.pages["studio"]
        win._choose_capture()
        assert s.tabs.currentWidget() == win.capture_panel
        win.capture_panel.source.setCurrentIndex(win.capture_panel.source.findData("region"))
        assert win.capture_panel.coordinates.isVisible()
        win.capture_panel.source.setCurrentIndex(win.capture_panel.source.findData("window"))
        s.tabs.setCurrentIndex(2)
        app.processEvents()
        assert win.stack.currentWidget().horizontalScrollBar().maximum() == 0
        for key, expected in [("capture_fps", "29.9 fps"), ("send_fps", "28.5 fps"),
                              ("reconnects", "3"), ("overruns", "45"),
                              ("dropped", "47"), ("duplicates", "35")]:
            assert s.values[key].text() == expected
        assert s.values["p95_ms"].text().startswith("22.8")
        assert s.changed.toPlainText() == "3–5, 23, 47–48, 50, 73, 93"
        e.metrics.snapshot.return_value.update(p50_ms=None, p95_ms=None, changed=[])
        win._tick()
        assert s.values["p50_ms"].text() == s.values["p95_ms"].text() == "—"
        assert s.changed.toPlainText() == "—"
        cfg.set("power", False)
        for name in ("settings", "studio"):
            win.sidebar.setCurrentRow(win.pages[name])
            win.refresh()
            assert win.stack.currentIndex() == win.pages[name]
            assert not cfg["power"] and cfg["mode"] == before["mode"]
        win.sidebar.setCurrentRow(win.pages["flow"])
        assert cfg["mode"] == "flow" and cfg["power"]
        win.tray = None
        win.close()
        win.deleteLater()

    win = create("en", check=True)
    assert not win.studio.wizard_button.isEnabled()
    win.tray = None
    win.close()
    win.deleteLater()
    gui.list_ports.assert_not_called()
    gui.list_sources.assert_not_called()
    capture.monitors.assert_not_called()
    capture.window_choices.assert_not_called()

    # Use real modal controls but fake the source list. No engine thread is started.
    win = create("ru", demo=False)
    assert not win.studio.demo_hint.isVisible() and win.capture_panel.apply_button.isEnabled()
    cfg = win.cfg
    win.engine.detected_model = "SKA134"
    win.engine.restart_capture = Mock()
    display = ("DISPLAY1", 0, 0, 3440, 1440, True)
    capture.monitors = Mock(return_value=[display])
    original = deepcopy(cfg.data)

    def fill_wizard():
        dialog = app.activeModalWidget()
        if not isinstance(dialog, studio_panel.Wizard):
            return
        dialog.monitor.setCurrentIndex(dialog.monitor.findData(0))
        dialog.next_button.click()
        dialog.counts[1].setValue(100)
        dialog.next_button.click()
        dialog.next_button.click()
        dialog.limit.setValue(64)
        dialog.next_button.click()
        dialog.next_button.click()

    # A modal failure should fail the test rather than leave a blocking dialog.
    def reject_leftover():
        if app.activeModalWidget():
            app.activeModalWidget().reject()

    QTimer.singleShot(1, fill_wizard)
    QTimer.singleShot(2000, reject_leftover)
    win.studio.wizard_button.click()
    assert cfg["brightness_limit"] == 64 and cfg["brightness"] == original["brightness"]
    assert cfg["model"] == "custom" and win.custom_spins[1].value() == 100
    assert win.capture_panel.chooser.currentData() == (0, "DISPLAY1")
    win.engine.restart_capture.assert_called_once()
    assert win.offset_spin.minimum() == -1200 and win.offset_spin.maximum() == 1200
    cfg.set("offset", -775)
    cfg.set("generic_segments", [21, 50, 23, 44])
    win.profiles_panel.applied.emit()
    assert win.offset_spin.value() == -775
    assert [spin.value() for spin in win.output_panel.segments] == [21, 50, 23, 44]
    win.capture_panel.applied.emit()
    assert win.stack.currentIndex() == win.pages["studio"]
    win.tray = None
    win.close()
    SerialDevice.open.assert_not_called()
    capture.ScreenCapture.start.assert_not_called()
    capture.window_choices.assert_not_called()


if __name__ == "__main__":
    _exercise()
