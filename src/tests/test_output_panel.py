"""Controller settings must remain an offline draft until the user applies them."""

import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_output_panel():
    # The hotkey tests can already own a QCoreApplication, so use a fresh GUI process.
    pytest.importorskip("PySide6")
    result = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve())],
        cwd=ROOT, env=dict(os.environ, QT_QPA_PLATFORM="offscreen"),
        capture_output=True, encoding="utf8", errors="replace", timeout=40,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _exercise_panel():
    sys.path.insert(0, str(ROOT))
    from PySide6.QtWidgets import QApplication
    from ambiluz import i18n, outputs
    from ambiluz.output_panel import LABELS, OutputPanel

    app = QApplication([])
    cfg = dict(output_type="skydimo", generic_port="", generic_baud=115200,
               generic_segments=[0, 0, 0, 0], wled_ip="", model="auto", port="auto")
    attempts, changes, selections = [], [], []

    class Engine:
        def set_output(self, settings):
            attempts.append(settings.copy())
            if settings["output_type"] != "skydimo":
                outputs.validate_output(settings)
            cfg.update(settings)

    for lang in i18n.LANGUAGES:
        i18n.set_lang(lang)
        assert LABELS[lang].keys() == LABELS["en"].keys()
        assert all(v.strip() for v in LABELS[lang].values())
        panel = OutputPanel(cfg, Engine())
        panel.resize(580, 280)
        panel.show()
        app.processEvents()
        assert panel.apply_button.text() == LABELS[lang]["apply"]
        assert panel.kind.currentData() == "skydimo"
        assert not panel.apply_button.isEnabled()
        assert not panel.usb_row.isVisible() and not panel.lan_row.isVisible()
        assert not panel.geometry_row.isVisible()
        panel.kind.setCurrentIndex(panel.kind.findData("adalight"))
        app.processEvents()
        assert panel.usb_row.isVisible() and panel.geometry_row.isVisible()
        assert not panel.lan_row.isVisible() and panel.minimumSizeHint().width() <= 580
        assert panel.segments[1].accessibleName() == i18n._("Arriba")
        panel.close()

    assert not attempts
    panel = OutputPanel(cfg, Engine())
    panel.applied.connect(changes.append)
    panel.selection_changed.connect(selections.append)
    panel.show()
    before = cfg.copy()
    panel.kind.setCurrentIndex(panel.kind.findData("adalight"))
    panel.port.setText("auto")
    panel.baud.setCurrentIndex(panel.baud.findData(250000))
    panel.apply_button.click()
    assert panel.feedback.text() == panel.labels["manual"]
    assert not attempts and not changes and cfg == before
    for field, count in zip(panel.segments, [12, 36, 13, 28]):
        assert field.maximum() == 300
        field.setValue(count)
    panel.apply_button.click()
    assert panel.feedback.text() == panel.labels["port_error"]
    assert not changes and cfg == before
    panel.port.setText(" com7 ")
    assert cfg == before
    panel.apply_button.click()
    assert cfg["generic_port"] == "COM7" and cfg["generic_baud"] == 250000
    assert cfg["generic_segments"] == [12, 36, 13, 28]
    assert cfg["model"] == cfg["port"] == "auto"
    assert changes == ["adalight"] and not panel.apply_button.isEnabled()
    panel.apply_button.click()
    assert len(attempts) == 2
    panel.port.setText("COM99")
    panel.kind.setCurrentIndex(panel.kind.findData("wled"))
    panel.address.setText("1.1.1.1")
    assert panel.lan_row.isVisible() and not panel.usb_row.isVisible()
    assert cfg["output_type"] == "adalight"
    panel.apply_button.click()
    assert panel.feedback.text() == panel.labels["ip_error"]
    assert changes == ["adalight"] and cfg["wled_ip"] == ""
    panel.address.setText(" 192.168.1.42 ")
    for field, count in zip(panel.segments, [0, 60, 0, 0]):
        field.setValue(count)
    assert cfg["generic_segments"] == [12, 36, 13, 28]
    panel.apply_button.click()
    assert changes == ["adalight", "wled"]
    assert cfg["wled_ip"] == "192.168.1.42" and cfg["generic_port"] == "COM7"
    assert cfg["generic_segments"] == [0, 60, 0, 0]
    panel.close()

    again = OutputPanel(cfg, Engine())
    assert again.kind.currentData() == "wled" and not again.apply_button.isEnabled()
    assert [s.value() for s in again.segments] == [0, 60, 0, 0]
    again.applied.connect(changes.append)
    again.kind.setCurrentIndex(again.kind.findData("skydimo"))
    assert cfg["output_type"] == "wled"
    again.apply_button.click()
    assert selections == ["adalight", "wled"]
    assert changes == ["adalight", "wled", "skydimo"]
    assert cfg["output_type"] == "skydimo" and cfg["generic_segments"] == [0, 60, 0, 0]
    assert cfg["port"] == cfg["model"] == "auto"
    again.close()


if __name__ == "__main__":
    _exercise_panel()

