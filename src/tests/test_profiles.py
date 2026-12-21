"""Offline preset, calibration schema and UI regression tests."""

from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock, patch

import pytest

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ambiluz import calibration, models, profiles
from ambiluz.config import Config
from ambiluz.profiles import (CalibrationError, apply_calibration, apply_profile,
                              calibration_data, current_profile, read_calibration,
                              validate_calibration, write_calibration)


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def cfg(tmp_path):
    c = Config(str(tmp_path / "config.json"))
    for key, value in {
        "port": "COM12", "brightness": 87, "fps": 30, "wb_g": 82, "wb_b": 25,
        "model": "SKA134", "reverse": True, "offset": 12, "color_order": "GRB",
        "color_profiles": {"skydimo": {"red": [8, -10, 19]}, "wled": {"white": [0, 0, 2]}},
        "generic_port": "COM9", "wled_ip": "192.168.1.17", "brightness_limit": 94,
        "sync_gamma": 12, "sync_depth": 14, "sync_minlevel": 2,
    }.items():
        c.set(key, value)
    return c


def test_presets_restore_manual_after_restart(cfg):
    assert current_profile(cfg) == "stable"
    assert cfg["sync_smooth"] == 10 and cfg["sync_protection"]
    fixed = {k: deepcopy(v) for k, v in cfg.data.items() if k not in profiles.PROFILE_DEFAULTS}
    cfg.select_sync_region("left")
    cfg.set("sync_smooth", 28)
    cfg.set("sync_smooth_enabled", False)
    assert current_profile(cfg) == "manual"
    apply_profile(cfg, "cinema")
    assert cfg["sync_region"] == "auto" and cfg["sync_smooth"] > 10
    apply_profile(cfg, "games")
    assert cfg["sync_region"] == "full" and not cfg["sync_protection"]
    assert cfg["sync_smooth"] < 10
    cfg = Config(cfg.path)
    assert current_profile(cfg) == "games"
    apply_profile(cfg, "manual")
    assert cfg["sync_region"] == "left" and cfg["sync_smooth"] == 28
    assert not cfg["sync_smooth_enabled"]
    cfg.set("sync_smooth", 60)
    apply_profile(cfg, "stable")
    assert cfg["sync_smooth"] == 10
    apply_profile(cfg, "manual")
    assert cfg["sync_smooth"] == 60
    assert all(cfg[k] == value for k, value in fixed.items())


def test_presets_ignore_untrusted_snapshot(cfg):
    cfg.set("manual_sync", {"port": "COM10", "brightness": 0})
    apply_profile(cfg, "manual")
    assert cfg["port"] == "COM12" and cfg["brightness"] == 87
    with pytest.raises(ValueError):
        apply_profile(cfg, "custom")


def test_json_round_trip_is_connection_free(cfg, tmp_path):
    filename = tmp_path / "Калібрування.json"
    write_calibration(filename, cfg)
    payload = read_calibration(filename)
    assert payload["segments"] == [21, 51, 21, 0]
    assert payload["adjustments"]["red"] == [8, -10, 19]
    assert set(payload) == {"format", "version", "model", "segments", "color_order",
                            "reverse", "offset", "wb", "gamma", "brightness_limit", "adjustments"}
    raw = filename.read_text(encoding="utf-8")
    assert all(v not in raw for v in ("COM12", "COM9", "192.168.", "wled", "autostart", "serial"))
    for key, value in {"wb_g": 15, "model": "SK0127", "offset": 1, "brightness_limit": 20,
                       "sync_gamma": 28, "port": "COM7", "fps": 44, "brightness": 48}.items():
        cfg.set(key, value)
    engine = Mock()
    apply_calibration(cfg, engine, payload)
    engine.set_output.assert_not_called()
    assert calibration_data(Config(cfg.path)) == payload
    assert cfg["brightness"] == 48 and cfg["fps"] == 44 and cfg["port"] == "COM7"
    assert cfg["color_profiles"]["wled"] == {"white": [0, 0, 2]}
    payload["adjustments"]["red"][0] = 50
    assert cfg["color_profiles"]["skydimo"]["red"] == [8, -10, 19]


@pytest.mark.parametrize("name", list(models.MODELS))
def test_model_layout_exports_match_total(cfg, name):
    cfg.set("model", name)
    data = calibration_data(cfg)
    assert len(data["segments"]) == 4
    assert sum(data["segments"]) == sum(models.MODELS[name][1])


def test_automatic_and_custom_layouts(cfg):
    cfg.set("model", "auto")
    assert calibration_data(cfg)["segments"] is None
    engine = Mock(detected_model="SK0201")
    assert calibration_data(cfg, engine)["segments"] == [20, 0, 20, 0]
    cfg.set("model", "custom")
    cfg.set("custom_segments", [10, 25, 10, 23])
    data = calibration_data(cfg)
    cfg.set("custom_segments", [1, 2, 3, 4])
    apply_calibration(cfg, engine, data)
    assert cfg["model"] == "custom" and cfg["custom_segments"] == [10, 25, 10, 23]


@pytest.mark.parametrize("output", ["wled", "adalight"])
def test_generic_output_only_changes_geometry(cfg, output):
    engine = Mock()
    data = calibration_data(cfg)
    cfg.set("output_type", output)
    cfg.set("generic_segments", [10, 25, 10, 23])
    apply_calibration(cfg, engine, data)
    engine.set_output.assert_called_once_with({"generic_segments": [21, 51, 21, 0]})
    assert cfg["wled_ip"] == "192.168.1.17" and cfg["generic_port"] == "COM9"
    assert cfg["output_type"] == output and cfg["model"] == "SKA134"
    assert cfg["color_profiles"][output] == data["adjustments"]
    assert calibration_data(cfg)["model"] == "custom"


@pytest.mark.parametrize("key,value", [
    ("version", True), ("version", 2), ("format", "other"), ("model", "../../bad"),
    ("port", "COM19"), ("autostart", True), ("output_type", "wled"), ("fps", 55),
    ("wled_ip", "1.2.3.4"), ("brightness", 1), ("segments", [1, 2, 3, 4]),
    ("segments", [21, 51, 21, False]), ("segments", [21, 51, 21, 301]),
    ("reverse", 1), ("offset", True), ("offset", -1201), ("color_order", "rrr"),
    ("gamma", 10.0), ("gamma", 31), ("wb", [40, 101, 100]), ("wb", [1, 1]),
    ("brightness_limit", -1), ("brightness_limit", 0), ("brightness_limit", 101), ("adjustments", {}),
])
def test_untrusted_json_never_modifies_settings(cfg, key, value):
    data = calibration_data(cfg)
    data[key] = value
    original = deepcopy(cfg.data)
    engine = Mock()
    with pytest.raises(CalibrationError):
        apply_calibration(cfg, engine, data)
    engine.set_output.assert_not_called()
    assert cfg.data == original


def test_trim_validation_and_extra_keys(cfg):
    for key, value in [("port", [0, 0, 0]), ("green", [False, 0, 1]), ("gray", [-101, 2, 4])]:
        data = calibration_data(cfg)
        data["adjustments"][key] = value
        with pytest.raises(CalibrationError):
            validate_calibration(data)
    assert set(calibration_data(cfg)["adjustments"]) == set(calibration.ANCHORS)


def test_bad_files_and_paths(cfg, tmp_path):
    p = tmp_path / "file.json"
    raw = json.dumps(calibration_data(cfg))
    invalid = ['{"version":1,' + raw[1:], " " * (profiles.MAX_FILE_SIZE + 1),
               '{"path":"bad"}', "[" * 2000, "", "null"]
    for value in invalid:
        p.write_text(value, encoding="utf-8")
        with pytest.raises(CalibrationError):
            read_calibration(p)
    for unsafe in [tmp_path / ".." / "out.json", tmp_path / "other.json:stream.json",
                   tmp_path / "file.exe", cfg.path, r"\\host\share\profile.json"]:
        with pytest.raises(CalibrationError):
            write_calibration(unsafe, cfg)


def test_save_failure_rolls_back(cfg):
    before = deepcopy(cfg.data)
    payload = calibration_data(cfg)
    payload["wb"] = [100, 1, 2]
    cfg.save = Mock(side_effect=OSError)
    with pytest.raises(OSError):
        apply_calibration(cfg, Mock(), payload)
    assert cfg.data == before
    with pytest.raises(OSError):
        apply_profile(cfg, "games")
    assert cfg.data == before


def test_generic_layout_rejection_restores_previous_profile(cfg):
    cfg.set("output_type", "wled")
    cfg.set("generic_segments", [10, 25, 10, 23])
    original = deepcopy(cfg.data)
    data = calibration_data(cfg)
    data["segments"] = [1, 2, 3, 4]
    data["gamma"] = 18
    engine = Mock()
    engine.set_output.side_effect = ValueError
    with pytest.raises(CalibrationError, match="layout"):
        apply_calibration(cfg, engine, data)
    assert cfg.data == original
    assert Config(cfg.path).data == original


def test_export_failure_keeps_previous_file(cfg, tmp_path):
    path = tmp_path / "calibration.json"
    path.write_text("previous", encoding="utf8")
    with patch.object(profiles.os, "replace", side_effect=OSError):
        with pytest.raises(OSError):
            write_calibration(path, cfg)
    assert path.read_text(encoding="utf8") == "previous"
    assert not list(tmp_path.glob(".ambiluz-*.tmp"))


def test_profiles_panel(tmp_path):
    pytest.importorskip("PySide6")
    result = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), str(tmp_path)],
        cwd=ROOT, env=dict(os.environ, QT_QPA_PLATFORM="offscreen"),
        capture_output=True, encoding="utf8", errors="replace", timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _ui(root):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
    from ambiluz import i18n
    from ambiluz.profiles_panel import LABELS, ProfilesPanel

    app = QApplication([])
    assert app.platformName() == "offscreen"
    app.setQuitOnLastWindowClosed(False)
    engine = Mock(detected_model="SKA134")
    cfg = Config(str(root / "config.json"))
    cfg.set("model", "auto")
    for language in ("en", "ru", "uk"):
        i18n.set_lang(language)
        panel = ProfilesPanel(cfg, engine)
        panel.show()
        app.processEvents()
        assert LABELS[language].keys() == LABELS["en"].keys()
        assert panel.combo.currentData() == "stable"
        assert panel.combo.currentText() == LABELS[language]["stable"]
        panel.close()

    seen = []
    panel.applied.connect(lambda: seen.append(current_profile(cfg)))
    panel.combo.setCurrentIndex(panel.combo.findData("games"))
    assert seen == ["games"] and cfg["sync_smooth"] < 10
    cfg.set("sync_smooth", 49)
    panel.refresh()
    assert panel.combo.currentData() == "manual" and seen == ["games"]
    file = root / "settings.json"
    with patch.object(QFileDialog, "getSaveFileName", return_value=(str(file), "")):
        panel.export_button.click()
    assert panel.feedback.text() == LABELS["uk"]["exported"]
    old = cfg["sync_gamma"]
    cfg.set("sync_gamma", 23)
    checks = []

    def respond(accept):
        box = app.activeModalWidget()
        if isinstance(box, QMessageBox):
            checks.append("SKA134" in box.text() and "21 / 51 / 21 / 0" in box.text())
            checks.append(box.defaultButton() == box.escapeButton())
            for button in box.buttons():
                if box.buttonRole(button) == (QMessageBox.AcceptRole if accept else QMessageBox.RejectRole):
                    button.click()
                    return
            box.reject()

    with patch.object(QFileDialog, "getOpenFileName", return_value=(str(file), "")):
        QTimer.singleShot(10, lambda: respond(False))
        panel.import_button.click()
        assert cfg["sync_gamma"] == 23 and seen == ["games"]
        QTimer.singleShot(10, lambda: respond(True))
        panel.import_button.click()
        assert cfg["sync_gamma"] == old and seen == ["games", "manual"]
        assert len(checks) == 4 and all(checks)
        file.write_text("{}", encoding="utf8")
        panel.import_button.click()
        assert panel.feedback.text() == LABELS["uk"]["invalid"]


if __name__ == "__main__":
    _ui(Path(sys.argv[1]))
