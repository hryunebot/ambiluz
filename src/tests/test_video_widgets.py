"""Exercise the real modal entry point on synthetic images and a fake LED engine."""

import os
from pathlib import Path
import subprocess
import sys
import traceback
from unittest.mock import Mock, call, patch

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_video_widgets():
    # Other tests may already have a QCoreApplication. Give Qt its own process.
    pytest.importorskip("PySide6")
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve())], cwd=ROOT,
        env=dict(os.environ, QT_QPA_PLATFORM="offscreen"), timeout=45,
        capture_output=True, encoding="utf8", errors="replace",
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def _areas(app):
    import numpy as np
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from ambiluz import i18n
    from ambiluz.video_widgets import VideoAreas

    for language, label in (("ru", "Экран"), ("uk", "Екран"), ("en", "Screen")):
        i18n.set_lang(language)
        editor = VideoAreas()
        assert label in editor.buttons[0].text()
        assert editor.areas() == (None, None) and not editor.buttons[0].isEnabled()
        assert editor.minimumSizeHint().height() < 460
    changes = []
    editor.areasChanged.connect(lambda: changes.append(editor.areas()))
    canvas = editor.canvas
    frame = np.full((300, 800, 3), (32, 70, 124), dtype=np.uint8)
    editor.set_frame(frame[:, ::2])
    frame.fill(0)
    assert canvas.image.pixelColor(20, 20).getRgb()[:3] == (32, 70, 124)
    editor.resize(950, 560)
    editor.show()
    app.processEvents()

    def point(x, y):
        box = canvas.image_rect()
        return QPoint(round(box.x() + x*box.width()), round(box.y() + y*box.height()))

    def drag(start, end, cancel=False):
        QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, point(*start))
        QTest.mouseMove(canvas, point(*end))
        if cancel:
            QTest.keyClick(canvas, Qt.Key_Escape)
        QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, point(*end))
        app.processEvents()

    box = canvas.image_rect()
    assert box.width() / box.height() == pytest.approx(4/3) and box.x() > 50
    drag((-.05, .12), (.5, .35))  # letterbox
    drag((.5, .3), (.501, .4))    # too small
    drag((.2, .3), (.7, .6), cancel=True)
    assert not changes
    drag((.64, .73), (.18, .21))
    assert editor.active == 1
    assert editor.areas()[0] == pytest.approx((.18, .21, .64, .73), abs=.005)
    drag((.5, .46), (.9, .9))
    assert len(changes) == 1 and editor.areas()[1] is None
    drag((.74, .28), (.94, .71))
    assert editor.areas()[1] == pytest.approx((.74, .28, .94, .71), abs=.005)
    old = editor.areas()
    QTest.mouseClick(editor.buttons[0], Qt.LeftButton)
    drag((.64, .73), (.85, .61))  # invalid resize must preserve previous selection
    assert len(changes) == 2 and editor.areas() == old
    drag((.18, .21), (.13, .16))
    assert editor.areas()[0] == pytest.approx((.13, .16, .64, .73), abs=.005)
    drag((.4, .4), (.2, .3))
    assert editor.areas()[0] == pytest.approx((0, .06, .51, .63), abs=.005)
    assert editor.areas()[1] == old[1]
    before = editor.areas()
    editor.resize(470, 445)
    app.processEvents()
    editor.set_frame(frame[:, 1::2])
    assert editor.areas() == before and len(changes) == 4
    QTest.keyClick(canvas, Qt.Key_2)
    QTest.keyClick(canvas, Qt.Key_Delete)
    assert editor.areas() == (before[0], None)
    drag((.7, .7), (1.02, 1.02))
    assert editor.areas()[1] == pytest.approx((.7, .7, 1., 1.), abs=.005)
    QTest.mouseClick(editor.clear_button, Qt.LeftButton)
    assert editor.areas() == (None, None) and len(changes) == 7
    drag((.3, .1), (.6, .9))
    editor.set_frame(frame)
    assert editor.areas() == (None, None) and len(changes) == 9
    for invalid in (frame[:, :, 0], frame.astype(float), frame[:0]):
        with pytest.raises(ValueError):
            editor.set_frame(invalid)
    editor.set_frame(None)
    assert canvas.image.isNull() and not editor.buttons[0].isEnabled()
    editor.close()


def _patterns(app):
    import numpy as np
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog, QWidget
    from ambiluz import video_widgets as widgets
    from ambiluz.calibration import ANCHORS
    from ambiluz.video_fit import STEPS, PERIOD

    clock = [0.]
    colors = [ANCHORS.get(key, (0, 0, 0)) for key in STEPS]
    assert len(colors) == 20 and PERIOD == 1.2
    parent = QWidget()
    parent.show()
    engine = Mock(spec=["preview_color", "end_color_preview"])
    profile = {"red": [32, -8, 3]}
    dialog = widgets.PatternWindow(engine, profile, parent)
    app.processEvents()
    assert not dialog.isVisible() and not dialog.timer.isActive() and not engine.mock_calls

    def exercise(action):
        assert dialog.isFullScreen() and dialog.screen() == parent.screen()
        assert dialog.cursor().shape() == Qt.BlankCursor
        assert dialog.timer.isActive()
        clock[0] = 2.95
        dialog._tick()
        assert not engine.mock_calls
        if action == "cancel":
            QTest.keyClick(dialog, Qt.Key_Escape)
            return
        clock[0] = 3.
        dialog._tick()
        if action in ("error", "unavailable"):
            assert dialog.error and not dialog.isVisible()
            return
        if action == "click":
            QTest.mouseClick(dialog, Qt.LeftButton)
            return
        if action == "hide":
            dialog.hide()
            return
        if action == "escape":
            QTest.keyClick(dialog, Qt.Key_Escape)
            return
        for index, rgb in enumerate(colors):
            assert dialog.isVisible() and dialog.cursor().shape() == Qt.BlankCursor
            assert engine.preview_color.call_count == index + 1
            assert engine.preview_color.call_args == call(rgb, profile)
            # Only the synthetic widget's offscreen paint buffer is read here.
            img = dialog.grab().toImage().convertToFormat(QImage.Format_RGB888)
            data = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())
            assert np.all(data[:, :3*img.width()].reshape(-1, 3) == rgb)
            assert dialog._deadline == pytest.approx(clock[0] + PERIOD)
            clock[0] = dialog._deadline - .001
            dialog._tick()
            assert dialog.isVisible() and engine.preview_color.call_count == index + 1
            clock[0] = dialog._deadline + (.35 if index == 3 else 0.)
            dialog._tick()

    for action in ("complete", "cancel", "click", "escape", "hide", "error", "unavailable"):
        clock[0] = 0.
        engine.reset_mock()
        engine.preview_color.side_effect = ValueError if action == "error" else None
        engine.preview_color.return_value = action != "unavailable"
        errors = []

        def drive():
            try:
                exercise(action)
                assert not dialog.isVisible()
            except BaseException:
                errors.append(traceback.format_exc())
                dialog.reject()

        with patch.object(widgets, "monotonic", side_effect=lambda: clock[0]):
            QTimer.singleShot(0, drive)
            result = dialog.exec()
        assert not errors, "".join(errors)
        assert result == (QDialog.Accepted if action == "complete" else QDialog.Rejected)
        assert not dialog.timer.isActive() and not dialog.isVisible()
        assert bool(dialog.error) == (action in ("error", "unavailable"))
        engine.end_color_preview.assert_called_once_with()
        assert engine.mock_calls[-1] == call.end_color_preview()
        expected = len(colors) if action == "complete" else int(action != "cancel")
        assert engine.preview_color.call_count == expected
        dialog._tick()
        assert engine.preview_color.call_count == expected
        assert profile == {"red": [32, -8, 3]}
    parent.close()


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    assert os.environ["QT_QPA_PLATFORM"] == "offscreen"
    from PySide6.QtWidgets import QApplication
    application = QApplication([])
    assert application.platformName() == "offscreen"
    _areas(application)
    _patterns(application)
