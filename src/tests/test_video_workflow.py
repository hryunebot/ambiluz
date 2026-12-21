"""Exercise the portable video workflow with generated MP4s, a mock strip and offscreen Qt."""
import sys
import os
from pathlib import Path
import subprocess
from unittest.mock import Mock, patch
import tempfile
import time
import pytest

ROOT = Path(__file__).resolve().parents[2]
PAIR = ROOT / "measurements" / "phone"


def test_video_workflow():
    pytest.importorskip("PySide6")
    from ambiluz.video_reader import _find_ffmpeg
    try:
        _find_ffmpeg(PAIR)
    except ValueError:
        pytest.skip("Local FFmpeg not present")
    p = subprocess.run([sys.executable, "-B", "-X", "utf8", __file__],
                       env=dict(os.environ, QT_QPA_PLATFORM="offscreen"), timeout=90,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert p.returncode == 0, p.stdout + p.stderr


def exercise(folder):
    sys.path.insert(0, str(ROOT / "src"))
    from PySide6.QtWidgets import QApplication, QDialog, QFileDialog
    from PySide6.QtTest import QTest
    from PySide6.QtCore import QPoint, Qt
    from ambiluz import i18n, gui, calibration, profiles, video_dialog
    from ambiluz.video_dialog import VideoDialog
    from ambiluz.color_dialog import ColorDialog
    from ambiluz.config import Config

    app = QApplication([])
    assert app.platformName() == "offscreen"
    app.setQuitOnLastWindowClosed(False)
    from PySide6.QtGui import QFontDatabase, QFont
    font = Path(os.environ.get("WINDIR","")) / "Fonts" / "segoeui.ttf"
    if font.is_file() and QFontDatabase.addApplicationFont(str(font)) >= 0:
        app.setFont(QFont("Segoe UI", 10))
    app.setStyle("Fusion")
    app.setStyleSheet(gui.STYLE)
    app.setPalette(gui.dark_palette())
    i18n.set_lang("ru")
    cfg = Config(str(folder / "config.json"))
    cfg.set("model", "SKA134")
    cfg.set("brightness", 87)
    engine = Mock(demo=False, detected_model="SKA134")
    engine.preview_color.return_value = True
    original = calibration.current_profile(cfg)

    def screen(w, label):
        app.processEvents()
        if len(sys.argv) > 1:
            w.grab().save(str(Path(sys.argv[1]) / (label + ".png")))
        assert w.width() <= 1200 and w.height() <= 650, (label, w.width(), w.height())

    def wait(w):
        deadline = time.monotonic() + 30
        while w.worker is not None:
            app.processEvents()
            time.sleep(.01)
            assert time.monotonic() < deadline
        app.processEvents()

    def load(w, filename):
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(PAIR/filename), "")):
            w.load.click()
        wait(w)

    def mark(w):
        assert w.pages.currentWidget() is w.areas, w.notice.text()
        canvas = w.areas.canvas
        rect = canvas.image_rect()
        def point(x, y):
            return QPoint(round(rect.x() + rect.width()*x), round(rect.y()+rect.height()*y))
        for start, stop in ((.12,.38),(.62,.88)):
            QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, point(start,.30))
            QTest.mouseMove(canvas, point(stop,.70))
            QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, point(stop,.70))
            app.processEvents()
        assert w.analyze.isEnabled()
        screen(w, "areas")
        w.analyze.click()
        wait(w)
        assert w.pages.currentWidget() is w.panel, w.notice.text()
        assert w.panel.table.rowCount() == 15

    def flow(w):
        assert not w.first and w.pages.currentWidget() is w.guide
        w.show()
        screen(w, "start")
        load(w, "before.mp4")
        mark(w)
        assert w.panel.table.columnCount() == 4
        first = w.panel.selected_profile()
        assert first != original
        assert w.first["error"] > 5.
        screen(w, "draft")
        w.live.click()
        key = w.panel.selected_key()
        w.panel.warm.click()
        assert engine.preview_color.call_args.args[1] == w.panel.selected_profile()
        assert w.panel.selected_profile()[key] != first[key]
        QTest.mousePress(w.hold, Qt.LeftButton)
        assert engine.preview_color.call_args.args[1] == original
        QTest.mouseRelease(w.hold, Qt.LeftButton)
        assert engine.preview_color.call_args.args[1] == w.panel.selected_profile()
        w.panel.reset.click()
        assert w.panel.selected_profile() == first
        assert not list(folder.iterdir())
        # An unusable patch on the second take must not erase reviewed trims.
        from copy import deepcopy
        broken = deepcopy(w.first)
        next(row for row in broken["rows"] if row["key"] == key)["usable"] = False
        old, check = video_dialog._compare(w.first, broken, first, original)
        panel = video_dialog.VideoReport()
        panel.set_report(check, original, old)
        assert panel.selected_profile() == first
        panel.deleteLater()
        w.verify.click()
        assert w.measured == first and not w.has_preview
        screen(w, "again")
        load(w, "before.mp4")
        assert w.pages.currentWidget() is w.guide and "первая" in w.notice.text(), w.notice.text()
        load(w, "after.mp4")
        mark(w)
        assert w.panel.table.columnCount() == 5
        assert w.verified and w.panel.selected_profile() == first
        screen(w, "verified")
        print(w.panel.summary.text(), w.notice.text(), w.size())
        assert not list(folder.iterdir())
        w.apply.click()
        return w.result()

    with patch.object(VideoDialog, "exec", flow):
        result = video_dialog.launch_video(cfg, engine, None, original)
    assert result is not None and calibration.current_profile(cfg) == result
    backups = list(folder.glob("before-video-*.json"))
    assert len(backups) == 1 and profiles.read_calibration(backups[0])["adjustments"] == original
    assert cfg["brightness"] == 87 and cfg["fps"] == 30
    persisted = Path(cfg.path).read_bytes()
    for lang in ("ru","uk","en"):
        i18n.set_lang(lang)
        d = ColorDialog(cfg, engine)
        d.show()
        with patch.object(VideoDialog, "exec", return_value=QDialog.Rejected) as run:
            d.video_button.click()
            run.assert_called_once()
        assert d.isVisible() and d.draft == result
        d.reject()
    assert Path(cfg.path).read_bytes() == persisted and list(folder.glob("before-video-*.json")) == backups
    # Cancelling an asynchronous read must leave the dialog usable.
    w = VideoDialog(engine, original)
    w.show()
    w._read(str(PAIR/"before.mp4"))
    w.cancel.click()
    wait(w)
    assert w.isVisible() and w.first is None
    w.reject()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        exercise(Path(temp))
