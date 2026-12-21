"""Test a staged domain editor with fictitious sites and an offscreen Qt process."""

from unittest.mock import Mock, patch
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_site_editor():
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
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton
    from ambiluz import gui, i18n, site_dialog
    from ambiluz.config import Config
    from ambiluz.profiles_panel import ProfilesPanel
    from ambiluz.site_dialog import SiteDialog

    app = QApplication([])
    assert app.platformName() == "offscreen"
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    app.setStyleSheet(gui.STYLE)
    app.setPalette(gui.dark_palette())

    def row_for(dialog, host):
        return next(i for i in range(dialog.table.rowCount()) if dialog.table.item(i, 0).text() == host)

    builtins = {"film.example.org": "edges", "show.example.org": "anime"}
    with patch.dict(site_dialog.BUILTINS, builtins, clear=True):
        for language, anime, edges in (("ru", "Аниме", "Края"), ("uk", "Аніме", "Краї"),
                                       ("en", "Anime", "Edges"), ("fr", "Anime", "Edges")):
            i18n.set_lang(language)
            original = {"mine.example.org": "edges"}
            dlg = SiteDialog(original)
            dlg.resize(810, 510)
            dlg.show()
            app.processEvents()
            assert dlg.table.rowCount() == 3
            assert dlg.width() <= 810 and dlg.height() <= 510
            assert dlg.table.horizontalScrollBar().maximum() == 0
            for w in dlg.findChildren(QLabel) + dlg.findChildren(QPushButton):
                if w.isVisible():
                    assert w.width() >= w.minimumSizeHint().width(), (language, w.text())
                    assert w.height() >= w.heightForWidth(w.width()) - 1, (language, w.text())
            row = row_for(dlg, "show.example.org")
            QTest.mouseClick(dlg.table.viewport(), Qt.LeftButton,
                             pos=dlg.table.visualItemRect(dlg.table.item(row, 0)).center())
            assert dlg.domain.text() == "show.example.org"
            assert not dlg.remove.isEnabled() and dlg.mode.currentText() == anime
            dlg.probe.setText("m.show.example.org")
            QTest.keyClick(dlg.probe, Qt.Key_Return)
            assert dlg.check_result.text() == anime and dlg.selected_rules() == original
            dlg.mode.setCurrentIndex(dlg.mode.findData("edges"))
            dlg.add.click()
            row = row_for(dlg, "show.example.org")
            assert dlg.table.item(row, 1).text() == anime
            assert dlg.table.item(row, 2).text() == dlg.check_result.text() == edges
            assert dlg.remove.isEnabled() and dlg.table.rowCount() == 3
            dlg.remove.click()
            assert dlg.selected_rules() == original and dlg.check_result.text() == anime
            assert not dlg.remove.isEnabled()
            dlg.domain.setText("  My.Example.org  ")
            dlg.mode.setCurrentIndex(dlg.mode.findData("anime"))
            dlg.add.click()
            assert dlg.selected_rules()["my.example.org"] == "anime"
            dlg.mode.setCurrentIndex(dlg.mode.findData("edges"))
            dlg.add.click()
            assert dlg.selected_rules()["my.example.org"] == "edges"
            dlg.remove.click()
            assert dlg.selected_rules() == original
            dlg.probe.setText("new.example.org")
            dlg.check.click()
            assert dlg.check_result.text().startswith(edges)
            assert dlg.selected_rules() == original
            for invalid in ("https://new.example.org", "news.example.org/watch", "bad.example.org:80"):
                dlg.probe.setText(invalid)
                dlg.check.click()
                assert dlg.check_result.text() == site_dialog._t("bad")
                dlg.domain.setText(invalid)
                dlg.add.click()
                dlg.apply.click()
                assert dlg.status.text() == site_dialog._t("invalid")
                assert dlg.selected_rules() == original and dlg.isVisible()
            dlg.cancel.click()
            assert dlg.result() == QDialog.Rejected
            assert original == {"mine.example.org": "edges"}
            assert site_dialog.BUILTINS == builtins
            dlg.deleteLater()

        full = {f"channel{i}.example.org": "edges" for i in range(100)}
        dlg = SiteDialog(full)
        dlg.domain.setText("extra.example.org")
        dlg.add.click()
        assert dlg.status.text() == site_dialog._t("limit")
        assert dlg.selected_rules() == full
        dlg.domain.setText("channel0.example.org")
        dlg.mode.setCurrentIndex(dlg.mode.findData("anime"))
        dlg.add.click()
        assert dlg.selected_rules()["channel0.example.org"] == "anime"
        assert full["channel0.example.org"] == "edges"
        dlg.deleteLater()

        # Exercise the actual button and modal confirmation. Only a custom rule
        # can reach the synthetic config. The test field is never copied.
        cfg = Config(str(ROOT / "tests/synthetic-site-rules.json"))
        cfg.set("sync_sampling", "auto")
        cfg.save = Mock()
        engine = Mock(active_sampling="edges", sampling_reason="unknown")
        panel = ProfilesPanel(cfg, engine)
        panel.show()
        app.processEvents()
        applied = []
        panel.applied.connect(lambda: applied.append(dict(cfg["site_rules"])))

        def edit_dialog(commit):
            editor = app.activeModalWidget()
            if not isinstance(editor, SiteDialog):
                return
            editor.domain.setText("custom.example.org")
            editor.mode.setCurrentIndex(editor.mode.findData("anime"))
            editor.add.click()
            editor.probe.setText("probe.example.org")
            editor.check.click()
            (editor.apply if commit else editor.cancel).click()

        for commit in (False, True):
            QTimer.singleShot(10, lambda: edit_dialog(commit))
            QTimer.singleShot(2000, lambda: app.activeModalWidget() and app.activeModalWidget().reject())
            QTest.mouseClick(panel.sites_button, Qt.LeftButton)
            if not commit:
                assert cfg["site_rules"] == {} and not cfg.save.called
        expected = {"custom.example.org": "anime"}
        assert applied == [expected] and cfg["site_rules"] == expected
        assert "probe.example.org" not in str(cfg.data)
        cfg.save.assert_called_once()
        assert not engine.mock_calls
        panel.close()


if __name__ == "__main__":
    _exercise()
