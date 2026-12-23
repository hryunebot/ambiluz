"""Placement through the real window, isolated from every screen and device."""

from copy import deepcopy
import os
from pathlib import Path
import subprocess
import sys
import traceback
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("scale", ["1", "1.5"])
def test_placement_editor(tmp_path, scale):
    pytest.importorskip("PySide6")
    # Keep Qt's process-wide DPI and application state out of the test runner.
    run = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), str(tmp_path)],
        cwd=ROOT, env=dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR=scale),
        capture_output=True, encoding="utf8", errors="replace", timeout=45,
    )
    assert run.returncode == 0, run.stdout + run.stderr


def _exercise(folder):
    sys.path.insert(0, str(ROOT))
    import numpy as np
    import serial
    from PySide6.QtCore import QPoint, QTimer, Qt
    from PySide6.QtGui import QFont, QFontDatabase
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from ambiluz import capture, gui, i18n, placement
    from ambiluz.audio import AudioCapture
    from ambiluz.config import Config
    from ambiluz.device import SerialDevice
    from ambiluz.engine import Engine
    from ambiluz.layout import LEFT, TOP, RIGHT, BOTTOM
    from ambiluz.placement_dialog import PlacementDialog

    app = QApplication([])
    assert app.platformName() == "offscreen"
    app.setQuitOnLastWindowClosed(False)
    font = Path(os.environ.get("WINDIR", "")) / "Fonts" / "segoeui.ttf"
    if font.is_file() and QFontDatabase.addApplicationFont(str(font)) >= 0:
        app.setFont(QFont("Segoe UI", 10))
    app.setStyle("Fusion")
    app.setPalette(gui.dark_palette())
    app.setStyleSheet(gui.STYLE)
    i18n.set_lang("ru")

    forbidden = Mock(side_effect=AssertionError("Real I/O or unsolicited preview"))
    Engine.start = Engine._subscribe_power_events = forbidden
    serial.Serial = SerialDevice.open = forbidden
    capture.ScreenCapture.start = AudioCapture.start = forbidden
    capture.monitors = capture.window_choices = forbidden
    gui.list_sources = gui.list_ports = forbidden
    gui.QSystemTrayIcon = Mock()
    gui.QSystemTrayIcon.isSystemTrayAvailable.return_value = False

    path = folder / "synthetic-ska134.json"
    cfg = Config(str(path))
    # Ensure that a logical zone, its channel order and its wire number differ.
    cfg.set("reverse", True)
    cfg.set("offset", 7)
    cfg.set("color_order", "GRB")
    cfg.save = Mock(wraps=cfg.save)

    def make_engine(config):
        engine = Engine(config, demo=True)
        engine.detected_model = "SKA134"
        engine.preview_zone = Mock(return_value=True)
        engine.end_zone_preview = Mock()
        engine.run_test = engine.preview_color = forbidden
        engine._ensure_layout()
        return engine

    engine = make_engine(cfg)
    layout = engine.layout
    assert layout.n == 93 and not placement.is_custom(layout)
    initial = deepcopy(placement.defaults(layout))
    assert [sum(p[0] == side for p in initial) for side in range(4)] == [21, 51, 21, 0]
    assert placement.points(layout) == initial

    def middle(side):
        return min((i for i, pt in enumerate(initial) if pt[0] == side),
                   key=lambda i: abs(initial[i][1] - .5))

    wire, top, right = map(middle, (LEFT, TOP, RIGHT))
    assert wire != layout.perm[wire]
    colors = np.array([(i + 20, 213 - i, 37 + 2*i) for i in range(93)], dtype=np.float32)
    engine.preview_colors = colors
    engine.preview_frame = np.full((90, 160, 3), [12, 28, 44], dtype=np.uint8)
    before = deepcopy(cfg.data)
    window = gui.MainWindow(cfg, engine, lambda: None)
    window.resize(1160, 680)
    window.show()
    app.processEvents()
    window._tick()
    preview = window.preview

    def frame_points():
        """Read only the synthetic offscreen widget, in physical pixels at the current DPI."""
        preview.refresh()
        app.processEvents()
        frame = preview.frame
        assert frame.isVisible()
        image = frame.grab().toImage()
        ratio = image.devicePixelRatio()
        assert abs(ratio - float(os.environ["QT_SCALE_FACTOR"])) < .01
        positions = []
        for index in (wire, top, right):
            point = frame.center(index)
            assert frame.rect().contains(point)
            pixel = QPoint(round(point.x() * ratio), round(point.y() * ratio))
            expected = tuple(map(int, colors[engine.layout.perm[index]]))
            actual = image.pixelColor(pixel).getRgb()[:3]
            assert actual == expected, (ratio, index, point, actual, expected)
            positions.append(point)
        return positions

    def modal(action):
        """A failed Qt slot must close the dialog and fail pytest, not time out."""
        visited, failures = [], []

        def drive():
            dialog = app.activeModalWidget()
            try:
                assert isinstance(dialog, PlacementDialog), dialog
                visited.append(True)
                assert dialog.canvas.isVisible()
                assert dialog.number.minimum() == 1 and dialog.number.maximum() == layout.n
                assert dialog.draft == placement.points(engine.layout)
                assert not dialog.lit
                # Exercise the optional silent layout mode separately.
                dialog.on_click.setChecked(False)
                action(dialog)
                assert not dialog.isVisible()
            except BaseException:
                failures.append(traceback.format_exc())
                if dialog is not None:
                    dialog.reject()

        assert preview.edit_button.isVisible() and preview.edit_button.isEnabled()
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(drive)
        timer.start(30)
        QTest.mouseClick(preview.edit_button, Qt.LeftButton)
        timer.stop()
        app.processEvents()
        assert not failures, failures
        assert visited == [True]

    def drag(dialog):
        canvas = dialog.canvas
        if dialog.rear.isChecked():
            dialog.rear.click()
        start, upper, opposite = (canvas.center(i) for i in (wire, top, right))
        assert start.x() < upper.x() < opposite.x()
        # SKA134 has no bottom LEDs. Reflect the top midpoint vertically,
        # then aim to the left of center to verify clockwise t on the bottom.
        target = QPoint(round(start.x() + .30 * (opposite.x() - start.x())),
                        start.y() + opposite.y() - upper.y())
        assert canvas.rect().contains(target)
        QTest.mousePress(canvas, Qt.LeftButton, pos=start)
        QTest.mouseMove(canvas, (start + target) / 2, delay=5)
        QTest.mouseMove(canvas, target, delay=5)
        QTest.mouseRelease(canvas, Qt.LeftButton, pos=target)
        app.processEvents()
        assert dialog.number.value() == wire + 1
        side, t = dialog.draft[wire]
        assert side == BOTTOM and abs(t - .70) < .08, (side, t, start, target)
        assert canvas.center(wire).y() > opposite.y()
        assert [i for i, pt in enumerate(dialog.draft) if pt != initial[i]] == [wire]
        assert placement.points(engine.layout) == initial
        assert cfg.data == before and not path.exists()

    def check_formats(dialog):
        # Simulate a 4:3 letterboxed window, independent of the physical monitor.
        sample = engine.preview_frame
        engine.preview_frame = np.zeros((120,160,3),np.uint8)
        engine.border_crop = (15,105,0,160,120,160)
        assert not dialog.draft is initial
        for width, height in ((1920,1080), (1280,1024), (1600,1200), (1920,1200),
                              (3440,1440), (5120,1440), (1080,1920)):
            engine.capture.panel_size = width, height
            engine.capture.screen_size = 800,600
            preview.refresh()
            dialog._tick()
            app.processEvents()
            for canvas in (dialog.canvas,preview.frame):
                rect = canvas.bounds()
                assert abs(rect.width()/rect.height() - width / height) < 1e-6
                for k in (wire,top,right):
                    assert canvas.rect().contains(canvas.center(k))
            dialog.number.setValue(wire+1)
            dialog.position.setValue(25.)
            assert dialog.draft[wire] == [LEFT,.75]
            r = dialog.canvas.bounds()
            assert abs(dialog.canvas.center(wire).y() - r.top() - .25*r.height()) <= 1.
            dialog.rear.click()
            assert dialog.side.currentIndex() == RIGHT and dialog.position.value() == 25
            dialog.rear.click()
            dialog.undo()
            assert dialog.draft == initial
        dialog.ratio.setCurrentIndex(dialog.ratio.findText("16:10"))
        assert abs(dialog.canvas.aspect - 1.6) < .0001
        dialog.ratio.setCurrentIndex(0)
        assert abs(dialog.canvas.aspect - .5625) < .0001
        engine.capture.panel_size = 1920,1080
        engine.preview_frame = sample
        engine.border_crop = None
        dialog._tick()
        app.processEvents()
        # Stretch a full side in one gesture. The opposite end must stay fixed.
        line = sorted((v,i) for i,(s,v) in enumerate(initial) if s == TOP)
        k = line[0][1]
        anchor = line[-1][1]
        canvas = dialog.canvas
        start = canvas.center(k)
        end = QPoint(start.x()+60, start.y())
        QTest.mousePress(canvas, Qt.LeftButton, Qt.ShiftModifier, start)
        QTest.mouseMove(canvas,end)
        QTest.mouseRelease(canvas,Qt.LeftButton,Qt.ShiftModifier,end)
        assert dialog.draft[k][1] > initial[k][1] + .05
        assert dialog.draft[top][1] > initial[top][1]
        assert dialog.draft[anchor] == initial[anchor]
        dialog.undo()
        assert dialog.draft == initial
        dialog.number.setValue(top+1)
        dialog.position.setValue(15.)
        dialog.rear.click()
        assert dialog.position.value()==85.
        dialog.position.setValue(17.)
        assert abs(dialog.draft[top][1]-.83)<1.e-6
        dialog.rear.click()
        assert dialog.position.value()==83.
        dialog.reject()
        engine.capture.panel_size = None

    def cancel_edits(dialog):
        engine.preview_zone.assert_not_called()
        if dialog.rear.isChecked():
            dialog.rear.click()
        left = dialog.canvas.center(wire)
        dialog.rear.click()
        assert dialog.rear.isChecked()
        mirrored = dialog.canvas.center(wire)
        assert mirrored.x() > dialog.canvas.width() / 2 > left.x()
        assert abs(mirrored.y() - left.y()) <= 1 and dialog.draft == initial
        dialog.rear.click()
        assert dialog.canvas.center(wire) == left and dialog.draft == initial
        drag(dialog)
        assert dialog.undo_button.isEnabled()
        dialog.undo_button.click()
        assert dialog.draft == initial  # One gesture, even with several move events.
        dialog.number.setValue(right + 1)
        engine.preview_zone.assert_not_called()
        engine.end_zone_preview.reset_mock()
        QTest.mouseClick(dialog.identify, Qt.LeftButton)
        engine.preview_zone.assert_called_once_with(
            "strip", [layout.n], False, 0, cfg["color_order"], [right], rgb=(0, 255, 0))
        engine.end_zone_preview.assert_not_called()
        assert dialog.lit
        QTest.mouseClick(dialog.identify, Qt.LeftButton)
        engine.end_zone_preview.assert_called_once()
        drag(dialog)
        QTest.keyClick(dialog, Qt.Key_Escape)

    expected = deepcopy(initial)

    def save_edit(dialog):
        drag(dialog)
        expected[wire] = list(dialog.draft[wire])
        dialog.apply_button.click()

    def reset(dialog):
        assert dialog.draft[wire][0] == BOTTOM
        dialog.reset_button.click()
        assert dialog.draft == initial
        assert placement.is_custom(engine.layout)  # Draft until Apply.
        dialog.apply_button.click()

    try:
        assert not preview.frame.isVisible()
        QTest.mouseClick(preview.button, Qt.LeftButton)
        left, upper, opposite = frame_points()
        assert left.x() < upper.x() < opposite.x() and upper.y() < left.y()
        modal(check_formats)
        modal(cancel_edits)
        cfg.save.assert_not_called()
        assert cfg.data == before and not path.exists()
        assert placement.points(engine._ensure_layout()) == initial
        modal(save_edit)
        moved = engine._ensure_layout()
        assert placement.is_custom(moved) and cfg.data != before
        np.testing.assert_allclose(placement.points(moved), expected, rtol=0, atol=1e-5)
        assert path.is_file()
        restored = make_engine(Config(str(path)))
        np.testing.assert_allclose(placement.points(restored.layout), expected, rtol=0, atol=1e-5)
        bottom, upper, opposite = frame_points()
        assert left.x() < bottom.x() < upper.x() and bottom.y() > opposite.y()
        modal(reset)
        restored = engine._ensure_layout()
        assert not placement.is_custom(restored) and placement.points(restored) == initial
        assert not placement.is_custom(make_engine(Config(str(path))).layout)
        assert frame_points()[0] == left
        QTest.mouseClick(preview.button, Qt.LeftButton)
        assert not preview.frame.isVisible()
        assert engine.preview_zone.call_count == 1
        forbidden.assert_not_called()
    finally:
        window.close()
        app.processEvents()


if __name__ == "__main__":
    _exercise(Path(sys.argv[1]))

