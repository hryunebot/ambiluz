"""Test manual calibration through a modal, offscreen Qt dialog. No LED hardware."""

from copy import deepcopy
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock, patch

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_manual_color_dialog():
    pytest.importorskip("PySide6")
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve())], cwd=ROOT,
        env=dict(os.environ, QT_QPA_PLATFORM="offscreen"), timeout=45,
        capture_output=True, encoding="utf8", errors="replace",
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def _exercise_dialog():
    sys.path.insert(0, str(ROOT))
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton
    from ambiluz import calibration, gui, i18n
    from ambiluz.color_dialog import ColorDialog
    from ambiluz.color_labels import text
    from ambiluz.config import Config

    app = QApplication([])
    assert app.platformName() == "offscreen"
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    app.setStyleSheet(gui.STYLE)
    app.setPalette(gui.dark_palette())
    cfg = Config(str(ROOT / "tests/synthetic-ska134.json"))
    cfg.save = Mock()
    cfg.set("color_profiles", {"skydimo": {"red": [1, -8, 5]}, "wled": {"blue": [14, 7, 2]}})
    previous = deepcopy(cfg["color_profiles"])
    original = calibration.current_profile(cfg)
    starting_brightness = cfg["brightness"]
    engine = Mock()

    def open_dialog(available=True):
        engine.reset_mock()
        engine.preview_color.return_value = available
        dialog = ColorDialog(cfg, engine)
        engine.preview_color.assert_not_called()
        dialog.show()
        app.processEvents()
        assert dialog.isModal()
        engine.preview_color.assert_called_once()
        return dialog

    for language in i18n.LANGUAGES:
        i18n.set_lang(language)
        dialog = open_dialog(False)
        assert dialog.notice.isVisible() and dialog.notice.text() == text("no_device")
        assert dialog.windowTitle() == text("title")
        assert dialog.width() <= 1240 and dialog.height() <= 650, language
        assert dialog.patch.width() >= 240 and dialog.patch.height() >= 175
        assert str(starting_brightness) in dialog.brightness.text()
        for w in dialog.findChildren(QLabel) + dialog.findChildren(QPushButton):
            if w.isVisible():
                assert w.width() >= w.minimumSizeHint().width(), (language, w.text())
                assert w.height() >= w.heightForWidth(w.width()) - 1, (language, w.text())
        dialog.close()
        engine.end_color_preview.assert_called_once_with()

    dialog = open_dialog()
    assert not dialog.prev_button.isEnabled()
    assert dialog.steps.count() == len(calibration.ANCHORS) + 1 == 16
    for index, (key, rgb) in enumerate({**calibration.ANCHORS, "black": (0, 0, 0)}.items()):
        if index:
            dialog.next_button.click()
        app.processEvents()
        assert dialog.steps.currentText() == text(key)
        assert engine.preview_color.call_count == index + 1
        assert engine.preview_color.call_args.args == (rgb, original)
        assert "#%02X%02X%02X" % rgb in dialog.codes.text()
        # Check the actual center pixel of this synthetic offscreen swatch.
        image = dialog.patch.grab().toImage()
        assert image.pixelColor(image.width() // 2, image.height() // 2).getRgb()[:3] == rgb
    assert not dialog.next_button.isEnabled() and not dialog.reset_step.isEnabled()
    assert all(not w.isEnabled() for w in dialog.sliders + dialog.spins)
    assert "black" not in dialog.draft
    dialog.prev_button.click()
    assert dialog.steps.currentData() == "rose"
    dialog.steps.setCurrentIndex(dialog.steps.findData("red"))
    dialog.sliders[0].setValue(-120)
    dialog.spins[1].setValue(110)
    dialog.spins[2].setValue(-17)
    assert [s.value() for s in dialog.spins] == [s.value() for s in dialog.sliders] == [-100, 100, -17]
    assert engine.preview_color.call_args.args[1]["red"] == [-100, 100, -17]
    assert cfg["color_profiles"] == previous
    assert engine.preview_color.call_args_list[3].args[1]["red"] == [1, -8, 5]
    assert "#FF0000" in dialog.codes.text()
    dialog.compare.click()
    assert engine.preview_color.call_args.args[1] == original and not dialog.apply_button.isEnabled()
    assert all(not s.isEnabled() for s in dialog.spins + dialog.sliders)
    assert [s.value() for s in dialog.spins] == [1, -8, 5]
    dialog.compare.click()
    assert [s.value() for s in dialog.spins] == [-100, 100, -17]
    dialog.next_button.click()
    dialog.spins[2].setValue(24)
    dialog.prev_button.click()
    dialog.reset_step.click()
    assert dialog.draft["red"] == [0, 0, 0] and dialog.draft["orange"] == [0, 0, 24]
    dialog.reset_all.click()
    assert dialog.draft == calibration.normalize({})
    dialog.cancel_button.click()
    engine.end_color_preview.assert_called_once_with()
    assert dialog.draft == original and cfg["color_profiles"] == previous
    cfg.save.assert_not_called()

    for exit_action in ("escape", "close", "hide", "cancel"):
        engine.reset_mock()
        dialog = ColorDialog(cfg, engine)

        def cancel():
            dialog.spins[1].setValue(33)
            if exit_action == "escape":
                QTest.keyClick(dialog, Qt.Key_Escape)
            elif exit_action == "close":
                dialog.close()
            elif exit_action == "hide":
                dialog.hide()
            else:
                dialog.cancel_button.click()

        QTimer.singleShot(0, cancel)
        assert dialog.exec() == QDialog.Rejected
        engine.end_color_preview.assert_called_once_with()
        assert dialog.draft == original and cfg["color_profiles"] == previous
        cfg.save.assert_not_called()

    # Disk errors roll back the configuration and stop the temporary test.
    dialog = open_dialog()
    dialog.spins[0].setValue(22)
    cfg.save.side_effect = OSError("test")
    dialog.apply_button.click()
    assert dialog.isVisible() and dialog.notice.text() == text("save_error")
    assert cfg["color_profiles"] == previous and dialog.draft == original
    engine.end_color_preview.assert_called_once_with()
    dialog.reject()
    cfg.save.reset_mock(side_effect=True)
    for failure in (False, ValueError("test")):
        dialog = open_dialog()
        dialog.spins[0].setValue(77)
        with patch.object(calibration, "save_profile", return_value=failure,
                          side_effect=failure if isinstance(failure, Exception) else None):
            dialog.apply_button.click()
        engine.end_color_preview.assert_called_once_with()
        assert cfg["color_profiles"] == previous and dialog.draft == original
        dialog.reject()

    dialog = open_dialog()
    dialog.spins[0].setValue(14)
    dialog.apply_button.click()
    assert dialog.result() == QDialog.Accepted and not dialog.isVisible()
    cfg.save.assert_called_once()
    engine.end_color_preview.assert_called_once_with()
    assert cfg["brightness"] == starting_brightness
    assert calibration.current_profile(cfg)["shadows"] == [14, 0, 0]
    assert cfg["color_profiles"]["wled"] == previous["wled"]


if __name__ == "__main__":
    _exercise_dialog()
