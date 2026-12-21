"""Exercise the setup wizard with synthetic monitors and no connected device."""

from copy import deepcopy
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

import pytest

pytest.importorskip("PySide6")
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ambiluz import models
from ambiluz.layout import Layout
from ambiluz.wizard import model_counts, wire_starts

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("model", sorted(models.MODELS))
@pytest.mark.parametrize("reverse", [False, True])
def test_corner_offsets_cover_every_led_once(model, reverse):
    counts = model_counts(model)
    kind, segments = models.MODELS[model]
    layout = Layout(kind, segments, reverse)
    assert sum(counts) == layout.n
    starts = wire_starts(counts, reverse)
    visited = []
    expected = ["bl", "tl", "tr", "br"]
    for corner, (offset, length) in starts.items():
        side = (expected.index(corner) - int(reverse)) % 4
        for step in range(length):
            first = int(layout.perm[offset + step])
            assert layout.side[first] == side
            visited.append(first)
    assert sorted(visited) == list(range(layout.n))


def test_modal_wizard():
    # Separate the GUI test from suites owning a non-graphical QCoreApplication.
    result = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve())],
        cwd=ROOT, env=dict(os.environ, QT_QPA_PLATFORM="offscreen"),
        capture_output=True, encoding="utf8", errors="replace", timeout=45,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _exercise_wizard():
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog
    from ambiluz import capture, gui, i18n
    from ambiluz.config import Config
    from ambiluz.engine import Engine
    from ambiluz.wizard import Wizard, COLORS, KEEP, _t

    app = QApplication([])
    assert app.platformName() == "offscreen"
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    app.setStyleSheet(gui.STYLE)
    app.setPalette(gui.dark_palette())
    monitors = [("DISPLAY2", -1920, 0, 1920, 1080, False), ("DISPLAY1", 0, 0, 3440, 1440, True)]
    capture.monitors = Mock(return_value=monitors)
    engine = Mock(detected_model="SKA134")
    engine._validate_output = Engine._validate_output

    def fresh(**changes):
        engine.reset_mock()
        engine.preview_zone.return_value = True
        cfg = Config(str(ROOT / "tests/synthetic-ska134.json"))
        cfg.data.update(model="auto", offset=0, reverse=True, brightness_limit=81, monitor=-1,
                        capture_display="", capture_source="monitor",
                        color_profiles={"skydimo": {"red": [5, 0, 2]}}, output_type="skydimo")
        cfg.data.update(changes)
        cfg.save = Mock()
        return cfg

    def open_dialog(cfg):
        dialog = Wizard(cfg, engine)
        dialog.show()
        app.processEvents()
        assert dialog.isModal() and dialog.width() <= 1240 and dialog.height() <= 650
        assert not engine.preview_zone.called and not engine.set_output.called
        return dialog

    def advance(dialog, n):
        for _ in range(n):
            dialog.next_button.click()
            app.processEvents()

    for lang in ["ru", "uk", "en", "fr"]:
        i18n.set_lang(lang)
        cfg = fresh()
        before = deepcopy(cfg.data)
        d = open_dialog(cfg)
        assert d.monitor.currentData() == -1
        assert d.monitor.count() == 3
        d.monitor.setCurrentIndex(d.monitor.findData(0))
        advance(d, 1)
        assert d._counts() == [21, 51, 21, 0]
        assert d.corner.currentData() == "br"
        d.counts[3].setValue(42)
        d.detect_button.click()
        assert d._counts() == [21, 51, 21, 0]
        advance(d, 1)
        assert not d.side_buttons[3].isEnabled()
        for i, indices in enumerate((range(21), range(21, 72), range(72, 93))):
            d.side_buttons[i].click()
            assert engine.preview_zone.call_args.args[5] == list(indices)
            assert engine.preview_zone.call_args.kwargs["rgb"] == COLORS[i]
        d.one_button.click()
        assert engine.preview_zone.call_args.args[5] == [92]
        d.led.setValue(93)
        assert engine.preview_zone.call_args.args[5] == [0]
        d.stop_button.click()
        engine.end_zone_preview.assert_called_once_with()
        d.led.setValue(8)
        assert engine.preview_zone.call_count == 5
        d.one_button.click()
        d.back_button.click()
        assert engine.end_zone_preview.call_count == 2
        advance(d, 1)
        d.one_button.click()
        advance(d, 1)
        assert engine.end_zone_preview.call_count == 3
        d.limit.setValue(55)
        d.gamma.setValue(1.9)
        d.channels[2].setValue(52)
        advance(d, 1)
        assert "DISPLAY2" in d.summary.text() and "55" in d.summary.text()
        assert cfg.data == before and not cfg.save.called
        advance(d, 1)
        assert d.result() == QDialog.Accepted
        assert cfg["brightness_limit"] == 55 and cfg["sync_gamma"] == 19 and cfg["wb_b"] == 52
        assert cfg["model"] == "auto" and cfg["monitor"] == 0 and cfg["capture_display"] == "DISPLAY2"
        assert cfg["color_profiles"] == before["color_profiles"] and cfg["brightness"] == before["brightness"]
        engine.restart_capture.assert_called_once_with()
        cfg.save.assert_called_once()

    # Opening immediately on launch must not substitute an unrelated default model.
    engine.detected_model = None
    cfg = fresh()
    d = open_dialog(cfg)
    advance(d, 1)
    assert d._counts() == [0, 0, 0, 0] and not d.next_button.isEnabled()
    d.detect_button.click()
    assert d.notice.text() == _t("waiting")
    engine.detected_model = "SKA134"
    d.detect_button.click()
    assert d._counts() == [21, 51, 21, 0] and d.next_button.isEnabled()
    d.reject()
    cfg.save.assert_not_called()

    # Reversed four-sided strip. The top-right corner enters the top edge
    # after the bottom and right sides have been walked in reverse.
    cfg = fresh(model="custom", custom_segments=[3, 4, 5, 6], offset=-6)
    d = open_dialog(cfg)
    advance(d, 1)
    assert d.corner.currentData() == "tr" and d.shift.value() == 1
    assert d._geometry()[:4] == ("perim4", [3, 4, 5, 6], True, -6)
    d.order.setCurrentText("GBR")
    d.shift.setValue(2)
    advance(d, 1)
    d.one_button.click()
    assert engine.preview_zone.call_args.args == ("perim4", [3, 4, 5, 6], True, 13, "GBR", [4])
    d.side_buttons[3].click()
    assert engine.preview_zone.call_args.args[5] == list(range(12, 18))
    advance(d, 3)
    assert cfg["offset"] == 13 and cfg["color_order"] == "GBR"
    engine.restart_capture.assert_not_called()

    # One-dimensional strips can test each channel even with no side edges.
    for output in ("adalight", "wled"):
        cfg = fresh(output_type=output, generic_port="COM8", wled_ip="192.168.5.20",
                    generic_segments=[0, 50, 0, 0], capture_source="region")
        d = open_dialog(cfg)
        assert d.monitor.currentData() == KEEP
        advance(d, 1)
        assert d._geometry()[:4] == ("strip", [50], True, 0)
        assert d.corner.currentData() == "tr"
        d.direction.setCurrentIndex(0)
        d.counts[1].setValue(55)
        assert d.corner.currentData() == "tl"
        advance(d, 1)
        d.one_button.click()
        for i in range(3):
            d.led_color.setCurrentIndex(i+1)
            assert engine.preview_zone.call_args.kwargs["rgb"] == COLORS[i]
        d.led.setValue(55)
        assert engine.preview_zone.call_args.args[5] == [54]
        advance(d, 3)
        engine.set_output.assert_called_once_with({"generic_segments": [0, 55, 0, 0]})
        assert cfg["output_type"] == output and cfg["capture_source"] == "region"
        engine.restart_capture.assert_not_called()

    for action in ["escape", "close", "hide", "cancel"]:
        cfg = fresh()
        before = deepcopy(cfg.data)
        d = Wizard(cfg, engine)

        def cancel():
            d.next_button.click()
            d.counts[0].setValue(22)
            d.next_button.click()
            d.side_buttons[1].click()
            if action == "escape":
                QTest.keyClick(d, Qt.Key_Escape)
            elif action == "cancel":
                d.cancel_button.click()
            elif action == "close":
                d.close()
            else:
                d.hide()

        QTimer.singleShot(0, cancel)
        assert d.exec() == QDialog.Rejected
        engine.end_zone_preview.assert_called_once_with()
        assert cfg.data == before and not cfg.save.called and not engine.set_output.called

    cfg = fresh()
    before = deepcopy(cfg.data)
    d = open_dialog(cfg)
    advance(d, 1)
    for spin in d.counts:
        spin.setValue(0)
    assert not d.next_button.isEnabled() and d.notice.text() == _t("missing")
    d.counts[0].setValue(22)
    advance(d, 1)
    engine.preview_zone.return_value = False
    d.side_buttons[0].click()
    assert d.notice.text() == _t("unavailable") and not d.map.indices
    advance(d, 2)
    cfg.save.side_effect = OSError("test")
    d.next_button.click()
    assert d.notice.text() == _t("error") and d.isVisible() and cfg.data == before
    d.reject()

    cfg = fresh()
    d = open_dialog(cfg)
    d.monitor.setCurrentIndex(d.monitor.findData(1))
    advance(d, 4)
    capture.monitors.return_value = monitors[:1]
    d.next_button.click()
    assert d.pages.currentIndex() == 0 and not cfg.save.called
    d.reject()


if __name__ == "__main__":
    _exercise_wizard()
