"""Exercise the public preview widget without a real display, profile, or serial connection."""
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
import pytest


@pytest.mark.parametrize("scale", ["1", "1.5"])
def test_zone_panel(scale):
    pytest.importorskip("PySide6")
    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", __file__],
                          cwd=Path(__file__).resolve().parents[1],
                          env=dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR=scale),
                          capture_output=True, text=True, encoding="utf8", errors="replace", timeout=25)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def exercise():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from ambiluz.layout import Layout
    from ambiluz import i18n, gui
    from ambiluz.strip_preview import StripPreview, sample_crop

    app = QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(gui.STYLE)
    assert app.platformName() == "offscreen"
    i18n.set_lang("uk")
    cfg = {"power": True, "mode": "sync"}
    e = SimpleNamespace(locked=False, sleeping=False, paused=False, test=None, demo=False,
                        _zone_preview=None, _color_preview=None, dev=object(), layout=None,
                        preview_colors=None, preview_frame=None, border_crop=None, active_sync_region="full")
    panel = StripPreview(e, cfg)
    panel.resize(780, panel.sizeHint().height())
    panel.show()
    app.processEvents()
    assert panel.clock.isActive() and not panel.frame.isVisible()
    bands = panel.bands
    assert not bands.parts and not panel.button.isChecked()
    e.preview_frame = np.full((66,160,3), [213,76,52], np.uint8)
    for kind, segments in (("perim3", [21,51,21]), ("perim4", [4,8,6,5]),
                           ("perim4", [0,7,0,3]), ("sides2", [10,10]), ("strip",[50])):
        for reverse, offset in ((False,0), (True,0), (False,7), (True,-3)):
            e.layout = layout = Layout(kind, segments, reverse, offset)
            original = np.arange(layout.n*3, dtype=np.float32).reshape(-1,3) % 250 + .6
            e.preview_colors = original.copy()
            panel.refresh()
            app.processEvents()
            assert len(bands.parts) == sum(x>0 for x in segments)
            assert bands.parts[-1][-1] == bands.width()
            image = bands.grab().toImage()
            ratio = image.devicePixelRatio()
            for code, ids, start, end in bands.parts:
                for k, led in enumerate(ids):
                    x = int(start + (end-start)*(k+.5)/len(ids))
                    point = QPoint(x, 38)
                    assert bands.at(point) == led and layout.side[led] == code
                    assert layout.perm[bands.wire_ids[led]-1] == led
                    pix = image.pixelColor(round(ratio*x), round(ratio*38))
                    assert pix.getRgb()[:3] == tuple(np.rint(original[led]).astype(int)), (pix, original[led])
            np.testing.assert_array_equal(e.preview_colors, original)
    e.layout = Layout("perim3", [21,51,21], True, 0)
    e.preview_colors = np.tile([1., 22.5, 188.9], (93,1))
    panel.refresh()
    QTest.mouseMove(bands, QPoint(3, 36))
    app.processEvents()
    assert "LED 93" in panel.detail.text() and "#0116BD" in panel.detail.text(), panel.detail.text()
    QTest.mouseMove(bands, QPoint(0,0))
    assert panel.sample() is None
    QTest.mouseClick(panel.button, Qt.LeftButton)
    app.processEvents()
    assert panel.frame.isVisible() and panel.sample() is e.preview_frame
    crop = (2,62,10,154,66,160)
    for region, expected in [("full", crop[:4]), ("movie", crop[:4]), ("top",(2,32,10,154)),
                             ("bottom",(32,62,10,154)), ("left",(2,62,10,82)), ("right",(2,62,82,154))]:
        assert sample_crop(crop, region)[:4] == expected
    for field in ("locked", "paused", "sleeping", "test", "_zone_preview", "_color_preview"):
        setattr(e, field, True)
        panel.refresh()
        assert not panel.button.isChecked() and panel.sample() is None
        if field != "test" and field != "_color_preview":
            assert bands.colors is None
        setattr(e, field, None if field.startswith("_") else False)
        panel.refresh()
        panel.button.click()
    e.preview_frame = None
    panel.refresh()
    assert panel.sample() is None and panel.detail.text() == panel.text[8]
    e.dev = None
    panel.refresh()
    assert panel.detail.text() == panel.text[10]
    e.layout = Layout("strip", [1140])
    panel.refresh()
    assert bands.colors is None
    e.preview_colors = np.zeros((1140,3), np.uint8)
    panel.refresh()
    assert not panel.grab().isNull()
    panel.hide()
    assert not panel.clock.isActive() and not panel.button.isChecked()
    assert cfg == {"power":True,"mode":"sync"}


if __name__ == "__main__":
    exercise()
