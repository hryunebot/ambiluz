"""Check the calibration wizard's controls and all color names in each locale."""

import pytest

from ambiluz import color_labels, i18n
from ambiluz.calibration import ANCHORS
from ambiluz.color_labels import text


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
def test_calibration_labels_are_complete(monkeypatch, lang):
    monkeypatch.setattr(i18n, "current", lang)
    expected = set(ANCHORS) | {
        "black", "title", "next", "prev", "original", "reset_step", "reset_all",
        "apply", "cancel", "instructions", "brightness", "red_ch", "green_ch",
        "blue_ch", "no_device", "save_error",
    }
    labels = color_labels.LABELS[lang]
    assert expected <= labels.keys()
    assert labels.keys() == color_labels.LABELS["en"].keys()
    assert all(isinstance(v, str) and v.strip() and text(k) == v for k, v in labels.items())
    assert len({text(k) for k in [*ANCHORS, "black"]}) == len(ANCHORS) + 1
    for channel, key in zip("RGB", ("red_ch", "green_ch", "blue_ch")):
        assert channel in text(key) and channel in text("instructions")


def test_language_switch_and_english_fallback(monkeypatch):
    monkeypatch.setattr(i18n, "current", "uk")
    assert text("title") == "Налаштувати кольори"
    monkeypatch.setattr(i18n, "current", "ru")
    assert text("title") == "Настроить цвета"
    monkeypatch.delitem(color_labels.LABELS["ru"], "title")
    assert text("title") == "Adjust colors"
    monkeypatch.setattr(i18n, "current", "unknown")
    assert text("title") == "Adjust colors"
