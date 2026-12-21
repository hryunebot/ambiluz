"""Manual and automatic sampling stay independent of profiles. No real title or device."""

from copy import deepcopy
from unittest.mock import Mock
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_manual_sampling():
    pytest.importorskip("PySide6")
    # A preceding test can own a non-GUI QCoreApplication.
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve())], cwd=ROOT,
        env=dict(os.environ, QT_QPA_PLATFORM="offscreen"), timeout=45,
        capture_output=True, encoding="utf8", errors="replace",
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def _exercise():
    sys.path.insert(0, str(ROOT))
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QScrollArea
    from ambiluz import capture, gui, i18n
    from ambiluz.config import Config
    from ambiluz.profiles import current_profile
    from ambiluz.profiles_panel import ProfilesPanel
    from ambiluz.studio_panel import StudioPanel

    app = QApplication([])
    assert app.platformName() == "offscreen"
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    app.setStyleSheet(gui.STYLE)
    app.setPalette(gui.dark_palette())
    for language, edges, anime in (("ru", "Края", "Аниме"), ("uk", "Краї", "Аніме"),
                                   ("en", "Edges", "Anime"), ("fr", "Edges", "Anime")):
        i18n.set_lang(language)
        cfg = Config(str(ROOT / "tests/synthetic-sampling.json"))
        cfg.save = Mock()
        original = deepcopy(cfg.data)
        engine = Mock()
        panel = ProfilesPanel(cfg, engine)
        panel.resize(732, 159)
        panel.show()
        app.processEvents()
        changes, requests = [], []
        panel.applied.connect(lambda: changes.append(cfg["sync_sampling"]))
        panel.video_requested.connect(lambda: requests.append(True))
        assert panel.edges_button.text() == edges and panel.anime_button.text() == anime
        assert cfg["sync_sampling"] == "edges" and cfg["anime_depth"] == 34
        assert panel.edges_button.isChecked() and not panel.depth.isVisible()
        QTest.mouseClick(panel.video_button, Qt.LeftButton)
        assert requests == [True] and not changes
        assert cfg.data == original and not cfg.save.called and not engine.mock_calls
        QTest.mouseClick(panel.anime_button, Qt.LeftButton)
        app.processEvents()
        assert changes == ["anime"] and panel.anime_button.isChecked()
        assert panel.depth.isVisible() and panel.depth_slider.isVisible()
        assert panel.depth.value() == panel.depth_slider.value() == 34
        assert cfg.data == dict(original, sync_sampling="anime")
        assert current_profile(cfg) == "stable"
        assert panel.depth.minimum() == 20 and panel.depth.maximum() == 45
        panel.depth.setValue(15)
        assert panel.depth_slider.value() == cfg["anime_depth"] == 20
        panel.depth_slider.setValue(54)
        assert panel.depth.value() == cfg["anime_depth"] == 45
        assert cfg.save.call_count == len(changes) == 3
        panel.depth_slider.setSliderDown(True)
        panel.depth_slider.setSliderPosition(39)
        assert panel.depth.value() == 39 and cfg["anime_depth"] == 45
        panel.depth_slider.setSliderDown(False)
        assert cfg["anime_depth"] == 39 and cfg.save.call_count == 4
        for preset in ("cinema", "games", "manual", "stable"):
            panel.combo.setCurrentIndex(panel.combo.findData(preset))
            assert current_profile(cfg) == preset
            assert cfg["sync_sampling"] == "anime" and cfg["anime_depth"] == 39
            app.processEvents()
            assert panel.width() <= 732 and panel.height() <= 210, panel.minimumSizeHint()
            for field in panel.findChildren(QLabel) + panel.findChildren(QPushButton):
                if field.isVisible():
                    assert field.width() >= field.minimumSizeHint().width(), (language, field.text())
                    assert field.height() >= field.minimumSizeHint().height(), (language, field.text())
                    assert field.height() >= field.heightForWidth(field.width()) - 1, field.text()
        panel.edges_button.click()
        assert not panel.depth.isVisible() and cfg["anime_depth"] == 39
        panel.combo.setCurrentIndex(panel.combo.findData("cinema"))
        assert cfg["sync_sampling"] == "edges" and not panel.depth.isVisible()
        panel.anime_button.click()
        assert panel.depth.value() == 39 and panel.depth.isVisible()
        count = len(changes)
        panel.anime_button.click()
        assert len(changes) == count
        cfg.save.side_effect = OSError("synthetic")
        panel.depth.setValue(28)
        assert panel.depth.value() == cfg["anime_depth"] == 39
        panel.edges_button.click()
        assert panel.feedback.isVisible() and panel.anime_button.isChecked()
        assert cfg["sync_sampling"] == "anime" and len(changes) == count
        cfg.set("anime_depth", 30)
        cfg.set("sync_sampling", "edges")
        panel.refresh()
        assert not panel.depth.isVisible() and panel.depth.value() == 30
        assert len(changes) == count and not engine.mock_calls
        cfg.save.side_effect = None
        assert not panel.keywords.isVisible() and not panel.active_timer.isActive()
        assert cfg["anime_keywords"] == "аниме, аніме, anime, ани, ani, ані"
        engine.active_sampling = "edges"
        QTest.mouseClick(panel.auto_button, Qt.LeftButton)
        app.processEvents()
        assert panel.auto_button.isChecked() and changes[-1] == cfg["sync_sampling"] == "auto"
        assert panel.depth.isVisible() and panel.depth.value() == 30
        assert panel.keywords.isVisible() and panel.keywords.text() == cfg["anime_keywords"]
        assert panel.sites_button.isVisible() and "Opera" in panel.sampling_hint.text()
        assert not panel.title_fallback.isChecked() and not panel.keywords.isEnabled()
        assert cfg["title_fallback"] is False
        words = cfg["anime_keywords"]
        panel.title_fallback.click()
        assert cfg["title_fallback"] is True and panel.keywords.isEnabled()
        panel.title_fallback.click()
        assert not panel.keywords.isEnabled() and cfg["anime_keywords"] == words
        assert cfg["title_fallback"] is False
        panel.title_fallback.click()
        assert panel.keywords.isEnabled()
        assert panel.active_timer.isActive() and panel.active_label.text().endswith(edges)
        assert panel.width() <= 732 and panel.height() <= 305, panel.minimumSizeHint()
        assert panel.keywords.width() > 300 and panel.keywords.maxLength() == 512
        engine.active_sampling = "anime"
        panel.active_timer.timeout.emit()
        assert panel.active_label.text().endswith(anime)
        engine.active_sampling = "unexpected string"
        panel.active_timer.timeout.emit()
        assert panel.active_label.text().endswith(edges)
        assert "unexpected string" not in panel.active_label.text()
        for reason in ("site", "unknown", "title", "unavailable", "pending", "manual"):
            engine.sampling_reason = reason
            panel.active_timer.timeout.emit()
            label = panel.labels["manual_reason" if reason == "manual" else reason]
            assert panel.active_label.text() == f"{label} · {edges}"
        engine.sampling_reason = "secret.example.org"
        panel.active_timer.timeout.emit()
        assert "secret.example.org" not in panel.active_label.text()

        edit = panel.keywords
        QTest.mouseClick(edit, Qt.LeftButton)
        edit.selectAll()
        edit.insert("anime, сериал, ані")
        assert edit.isModified() and cfg["anime_keywords"] != edit.text()
        panel.refresh()
        assert edit.text() == "anime, сериал, ані"
        count = len(changes)
        QTest.keyClick(edit, Qt.Key_Return)
        assert cfg["anime_keywords"] == "anime, сериал, ані" and len(changes) == count + 1
        panel.combo.setCurrentIndex(panel.combo.findData("games"))
        assert edit.text() == "anime, сериал, ані" and panel.auto_button.isChecked()
        assert cfg["sync_sampling"] == "auto" and current_profile(cfg) == "games"
        edit.setFocus()
        edit.selectAll()
        edit.insert("a" * 540)
        assert len(edit.text()) == 512
        panel.depth.setFocus()
        app.processEvents()
        assert cfg["anime_keywords"] == "a" * 512
        edit.setFocus()
        edit.selectAll()
        QTest.keyClick(edit, Qt.Key_Backspace)
        QTest.keyClick(edit, Qt.Key_Return)
        assert cfg["anime_keywords"] == "" and edit.placeholderText()
        cfg.save.side_effect = OSError("synthetic")
        edit.insert("test")
        QTest.keyClick(edit, Qt.Key_Return)
        assert cfg["anime_keywords"] == edit.text() == "" and panel.feedback.isVisible()
        cfg.save.side_effect = None
        QTest.mouseClick(panel.anime_button, Qt.LeftButton)
        assert not panel.active_timer.isActive() and panel.active_label.text().endswith(anime)
        assert not edit.isVisible() and panel.depth.isVisible()
        assert not panel.sites_button.isVisible() and not panel.title_fallback.isVisible()
        panel.auto_button.click()
        assert edit.text() == cfg["anime_keywords"] == ""
        QTest.mouseClick(panel.edges_button, Qt.LeftButton)
        assert cfg["sync_sampling"] == "edges" and cfg["anime_depth"] == 30
        assert not panel.active_timer.isActive() and not edit.isVisible()
        assert not panel.depth.isVisible() and not engine.mock_calls
        panel.close()
        panel.deleteLater()

    # Same viewport height as a 720p desktop with a taskbar and window frame.
    i18n.set_lang("ru")
    capture.monitors = Mock(side_effect=AssertionError("No display enumeration"))
    capture.window_choices = Mock(side_effect=AssertionError("No window enumeration"))
    cfg.save = Mock()
    engine = Mock(demo=True, self_check=False, paused=False, diag={}, active_sampling="edges")
    page = StudioPanel(cfg, engine)
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setWidget(page)
    area.resize(800, 263)
    area.show()
    app.processEvents()
    panel = page.profiles
    panel.auto_button.click()
    app.processEvents()
    assert area.horizontalScrollBar().maximum() == 0
    for widget in (panel.video_button, panel.auto_button, panel.keywords, panel.depth,
                   panel.sites_button, panel.title_fallback):
        assert widget.isVisible() and widget.visibleRegion().boundingRect() == widget.rect()
    for index in (1, 2):
        page.tabs.setCurrentIndex(index)
        app.processEvents()
        assert panel.auto_button.isVisible() and panel.active_label.isVisible()
        assert panel.sites_button.isVisible()
        assert panel.sampling_bar.geometry().bottom() < page.tabs.geometry().top()
    engine.active_sampling = "anime"
    QTest.qWait(600)
    assert panel.active_label.text().endswith("Аниме")
    panel.edges_button.click()
    assert cfg["sync_sampling"] == "edges" and page.tabs.currentIndex() == 2
    capture.monitors.assert_not_called()
    capture.window_choices.assert_not_called()
    area.close()


if __name__ == "__main__":
    _exercise()
