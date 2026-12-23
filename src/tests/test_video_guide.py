"""Check both paths into the video wizard without playing colors or reading a file."""

from copy import deepcopy
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock, patch

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("scale", ["1", "1.25"])
def test_video_guide(scale):
    pytest.importorskip("PySide6")
    run = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve())], cwd=ROOT,
        env=dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR=scale),
        capture_output=True, encoding="utf8", errors="replace", timeout=45,
    )
    assert run.returncode == 0, run.stdout + run.stderr


def _exercise():
    sys.path.insert(0, str(ROOT))
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFontDatabase, QFont
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QLabel, QPushButton
    from ambiluz import calibration, gui, i18n, video_dialog
    from ambiluz.video_labels import tr

    app = QApplication([])
    assert app.platformName() == "offscreen"
    app.setQuitOnLastWindowClosed(False)
    font = Path(os.environ.get("WINDIR", "")) / "Fonts" / "segoeui.ttf"
    if font.is_file() and QFontDatabase.addApplicationFont(str(font)) >= 0:
        app.setFont(QFont("Segoe UI", 10))
    app.setStyle("Fusion")
    app.setStyleSheet(gui.STYLE)
    app.setPalette(gui.dark_palette())
    # Reserve space for taskbar and window decoration at 1280 x 720.
    compact = os.environ["QT_SCALE_FACTOR"] == "1.25"
    width, height = (950, 470) if compact else (1000, 550)

    for language, entry in (("ru", "Калибровка по видео…"), ("uk", "Калібрування за відео…"),
                            ("en", "Video calibration…")):
        i18n.set_lang(language)
        base = calibration.normalize({"blue": [3, 4, 0]})
        measured = deepcopy(base)
        measured["blue"] = [5, 4, -2]
        sample = dict(draft=measured, error=4.1, start=.15, warnings=[],
                      rows=[dict(key=k, screen=rgb, wall=rgb, error=2., adjusted=k == "blue")
                            for k, rgb in calibration.ANCHORS.items()])
        engine = Mock()
        dialog = video_dialog.VideoDialog(engine, base)
        dialog.resize(width, height)
        dialog.show()

        def visible(page, index):
            app.processEvents()
            app.processEvents()
            assert dialog.pages.currentWidget() is page
            assert dialog.width() <= width and dialog.height() <= height, (language, dialog.size())
            assert dialog.steps[index].isVisible()
            assert len({w.styleSheet() for w in dialog.steps}) >= 2
            for widget in dialog.findChildren(QLabel) + dialog.findChildren(QPushButton):
                if not widget.isVisible() or not widget.text():
                    continue
                assert widget.width() >= widget.minimumSizeHint().width(), (language, widget.text())
                assert widget.height() >= widget.heightForWidth(widget.width()) - 1, (language, widget.text())

        assert tr("entry") == entry and dialog.windowTitle() == entry[:-1]
        visible(dialog.guide, 0)
        assert dialog.record_title.text() == tr("record")
        assert dialog.file_title.text() == tr("existing")
        assert dialog.load.isVisible() and dialog.show_series.isVisible()
        assert dialog.load.parentWidget() is not dialog.show_series.parentWidget()
        assert "24" in dialog.show_series.text() and "90" in dialog.privacy.text()
        assert not dialog.back.isVisible() and not engine.mock_calls
        with patch.object(video_dialog, "PatternWindow") as series, \
                patch.object(dialog, "_read") as read, \
                patch.object(QFileDialog, "getOpenFileName", return_value=("phone.mp4", "")):
            QTest.mouseClick(dialog.load, Qt.LeftButton)
            read.assert_called_once_with("phone.mp4")
            series.assert_not_called()
            series.return_value.exec.return_value = QDialog.Accepted
            QTest.mouseClick(dialog.show_series, Qt.LeftButton)
            assert series.call_args.args[1] == base and dialog.notice.text() == tr("ready")
            dialog._page(dialog.areas)
            visible(dialog.areas, 1)
            assert dialog.head.text() == tr("areas") and not dialog.analyze.isEnabled()
            assert dialog.replace.isVisible() and not dialog.show_series.isVisible()
            dialog.back.click()
            visible(dialog.guide, 0)
            dialog.first = sample
            dialog.summary = tr("warning")
            dialog.panel.set_report(sample, base)
            dialog._page(dialog.panel)
            visible(dialog.panel, 2)
            assert dialog.verify.text() == tr("verify") and not dialog.live.isChecked()
            dialog.verify.click()
            visible(dialog.guide, 0)
            assert dialog.load.text() == tr("open2") and dialog.instructions.text() == tr("second")
            assert dialog.file_instructions.text() == tr("second_file") and dialog.back.isVisible()
            dialog.show_series.click()
            assert series.call_args.args[1] == measured
            dialog._page(dialog.areas)
            assert dialog.head.text() == tr("areas2")
            dialog.back.click()
            dialog.back.click()
            visible(dialog.panel, 2)
            assert dialog.panel.selected_profile() == measured
            dialog.verified = True
            dialog.panel.set_report(sample, base, sample)
            dialog._page(dialog.panel)
            visible(dialog.panel, 2)
            assert dialog.head.text() == tr("result")
            assert dialog.verify.text() == tr("verify_again")
            assert dialog.panel.table.columnCount() == 5
            dialog.cancel.click()
            assert dialog.selected is None and not dialog.isVisible()
            assert not engine.mock_calls
        dialog.deleteLater()


if __name__ == "__main__":
    _exercise()
