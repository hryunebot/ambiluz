"""Check timing counters on the real diagnostics tab without starting the engine."""

from pathlib import Path
from unittest.mock import Mock

import pytest


def test_timing_on_diagnostics():
    # Other test modules use QCoreApplication, which cannot own widgets.
    import subprocess, sys, os
    pytest.importorskip("PySide6")
    run = subprocess.run([sys.executable, "-B", "-X", "utf8", __file__],
                         env=dict(os.environ, QT_QPA_PLATFORM="offscreen"),
                         capture_output=True, encoding="utf-8", errors="replace", timeout=45)
    assert run.returncode == 0, run.stdout + run.stderr


def _exercise(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from ambiluz import capture, gui, i18n
    from ambiluz.config import Config
    from ambiluz.engine import Engine

    app = QApplication.instance() or QApplication([])
    assert app.platformName() == "offscreen"
    old_style = app.styleSheet()
    app.setStyleSheet(gui.STYLE)
    forbidden = Mock(side_effect=AssertionError("No physical devices or profile writes"))
    monkeypatch.setattr(gui, "list_ports", forbidden)
    monkeypatch.setattr(gui, "list_sources", forbidden)
    monkeypatch.setattr(gui.QSystemTrayIcon, "isSystemTrayAvailable", lambda: False)
    monkeypatch.setattr(capture, "monitors", forbidden)
    monkeypatch.setattr(capture, "window_choices", forbidden)
    cfg = Config(str(Path(__file__).with_name("synthetic-timing.json")))
    cfg.save = forbidden
    engine = Engine(cfg, demo=True)
    original_lang = i18n.current
    try:
        for lang, title, unit in (("ru", "Циклы", "мс"), ("uk", "Цикли", "мс"),
                                  ("en", "Cycles", "ms"), ("fr", "Cycles", "ms")):
            i18n.set_lang(lang)
            engine.diag.update(late_checks=0, left_events=0, reused_pending=0, max_gap_ms=0.)
            engine.diag.pop("late_pairs", None)
            engine.diag.pop("pending_expired", None)
            win = gui.MainWindow(cfg, engine, lambda: None)
            win.resize(1060, 608)
            win.show()
            try:
                pane = win.studio
                pane.tabs.setCurrentIndex(2)
                app.processEvents()
                line = pane.timing
                assert line.isVisible() and line.text().startswith(title)
                assert "15 fps" in line.toolTip() and "80" in line.text()
                assert line.text().count("—") == 3
                engine.diag.update(late_checks=33, late_pairs=21, max_gap_ms=146.75,
                                   left_events=17, reused_pending=1035, pending_expired=12)
                win._tick()
                app.processEvents()
                cycles, pulses = line.text().splitlines()
                assert "33" in cycles and "21" in cycles and f"146.8 {unit}" in cycles
                assert "17" in pulses and "1035" in pulses and "12" in pulses
                assert win.stack.currentWidget().horizontalScrollBar().maximum() == 0
                assert line.height() >= line.heightForWidth(line.width()) - 1
                assert win.guard_values["left_events"].text() == "17"
                engine.diag.update(late_checks=34, late_pairs=22, pending_expired=13)
                win._tick()
                assert "34" in line.text() and "22" in line.text() and "13" in line.text()
            finally:
                win.close()
                win.deleteLater()
    finally:
        i18n.set_lang(original_lang)
        app.setStyleSheet(old_style)
    forbidden.assert_not_called()


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    with pytest.MonkeyPatch.context() as patches:
        _exercise(patches)
