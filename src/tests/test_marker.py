"""Click the Windows editor controls. Only the demo encoder can receive data."""
import os
from pathlib import Path
import sys
import subprocess
import traceback
from unittest.mock import patch

import pytest

@pytest.mark.parametrize("scale", ["1", "1.5"])
def test_marker(scale):
    pytest.importorskip("PySide6")
    task = subprocess.run([sys.executable, "-B", "-X", "utf8", __file__],
                          env=dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR=scale),
                          capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert not task.returncode, task.stdout + task.stderr

def exercise():
    from copy import deepcopy
    import numpy as np
    from PySide6.QtCore import QPoint, Qt, QTimer, QEvent
    from PySide6.QtGui import QColor, QFont, QFontDatabase
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QColorDialog
    from ambiluz import gui, i18n
    from ambiluz.strip_preview import StripPreview
    from ambiluz.placement_dialog import PlacementDialog
    from ambiluz.demo import DemoEngine, DemoConfig

    app = QApplication([])
    assert app.platformName() == "offscreen"
    app.setStyle("Fusion")
    app.setPalette(gui.dark_palette())
    font = Path(os.environ.get("WINDIR","")) / "Fonts" / "segoeui.ttf"
    if font.exists():
        QFontDatabase.addApplicationFont(str(font))
    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(gui.STYLE)
    i18n.set_lang("uk")
    cfg = DemoConfig()
    cfg.data.update(reverse=True, offset=7, color_order="GRB", brightness=87,
                    brightness_limit=100, led_placement=None)
    initial = deepcopy(cfg.data)
    engine = DemoEngine(cfg)
    dev = engine.dev
    packet = []
    dev.wait_until_ready = lambda: None
    dev._write_all = packet.append
    engine._fade = 1.

    def frame():
        engine._frame(1 + len(packet)/30., 1./30)
        assert packet[-1][:6] == b"Ada\x00\x00\x5d" and len(packet[-1]) == 285
        return np.frombuffer(packet[-1][6:], dtype=np.uint8).reshape(93,3)
    def lit(i, rgb):
        out = frame()
        assert np.flatnonzero(out.max(axis=1)).tolist() == [i], (out, i)
        assert tuple(out[i]) == rgb, (out[i], rgb)
    def normal():
        assert engine._zone_preview is None
        assert np.count_nonzero(frame().max(axis=1)) > 1

    normal()
    p = StripPreview(engine, cfg)
    p.resize(790, p.sizeHint().height())
    p.show()
    app.processEvents()
    def click(w, point=None):
        QTest.mouseClick(w, Qt.LeftButton, pos=point or w.rect().center())
    def run(widget, point, test):
        errors, seen = [], []
        def drive():
            d = app.activeModalWidget()
            try:
                assert isinstance(d, PlacementDialog)
                seen.append(1)
                test(d)
            except BaseException:
                errors.append(traceback.format_exc())
            finally:
                if d:
                    d.reject()
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(drive)
        timer.start(45)
        click(widget, point)
        timer.stop()
        app.processEvents()
        assert not errors, errors
        assert seen
        normal()
        assert cfg.data == initial

    def direct(d):
        assert not d.lit and d.on_click.isChecked()
        d.resize(780, 590)
        app.processEvents()
        assert d.width() <= 780 and d.height() <= 590, d.size()
        for k in (0, 92, 52):
            click(d.canvas, d.canvas.center(k))
            assert d.lit and d.number.value() == k+1
            lit(k, (64,0,0))
            assert d.canvas.rgb[k] == (0,255,0)
        click(d.rear)
        click(d.swatches["#ff00ff"])
        lit(52, (0,64,64))
        if os.environ.get("PRISM_EDITOR_TEST_IMAGE"):
            assert d.grab().save(os.environ["PRISM_EDITOR_TEST_IMAGE"])
        d.number.setValue(72)
        lit(71, (0,64,64))
        with patch.object(QColorDialog,"getColor",return_value=QColor("#0080ff")):
            click(d.custom)
        lit(71, (32,0,64))
        cfg.set("brightness_limit", 4)
        lit(71, (5,0,10))
        cfg.set("brightness_limit", 100)
        with patch.object(QColorDialog,"getColor",return_value=QColor("black")):
            click(d.custom)
        assert d.marker == "#0080ff"
        lit(71, (32,0,64))
        with patch.object(QColorDialog,"getColor",return_value=QColor()):
            click(d.custom)
        lit(71, (32,0,64))
        click(d.swatches["#ff0000"])
        QApplication.sendEvent(d, QEvent(QEvent.WindowDeactivate))
        d.showMinimized()
        app.processEvents()
        lit(71, (0,64,0))
        d.showNormal()
        app.processEvents()
        # Exercise the old expiry against a real event loop on one scale.
        if os.getenv("QT_SCALE_FACTOR") == "1":
            from time import monotonic
            start = monotonic()
            while monotonic() - start < 16.1:
                QTest.qWait(33)
                assert d.lit
                lit(71, (0,64,0))
        click(d.canvas, d.canvas.center(5))
        lit(5,(0,64,0))
        click(d.identify)
        normal()
        click(d.on_click)
        click(d.canvas, d.canvas.center(6))
        normal()
        click(d.on_click)
        click(d.canvas, d.canvas.center(6))
        lit(6,(0,64,0))
        engine.preview_zone("strip", [93], False, 0, "RGB", [9], (0,0,255))
        d._tick()
        assert not d.lit
        lit(9,(0,0,64))
        engine.end_zone_preview()
        click(d.canvas, d.canvas.center(6))
        assert d.lit
        engine.set_paused(True)
        d._tick()
        assert not d.lit and engine._zone_preview is None
        engine.set_paused(False)
        normal()
        d.number.setValue(91)
        lit(90, (0,64,0))

    run(p.edit_button, None, direct)
    def from_led(d, k):
        assert d.lit and d.number.value() == k+1, (d.lit,d.number.value(),k)
        lit(k, (0,64,0))
    p.refresh()
    point = QPoint(3,38)
    k = p.bands.wire_ids[p.bands.at(point)] - 1
    run(p.bands, point, lambda d: from_led(d,k))
    p.button.click()
    app.processEvents()
    p.refresh()
    run(p.frame, p.frame.center(0), lambda d: from_led(d,0))
    assert p.button.isChecked()
    p.hide()

if __name__ == "__main__":
    exercise()
