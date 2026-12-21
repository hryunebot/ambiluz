"""Ukrainian language selection and fallback behavior, without a real device."""

import string

import pytest

from ambiluz import i18n, winsys
from ambiluz.config import Config
from ambiluz.locales import en, uk


@pytest.fixture(autouse=True)
def restore_language():
    previous = i18n.current
    yield
    i18n.set_lang(previous)


def test_ukrainian_catalog_matches_english():
    i18n.set_lang("uk")
    assert ("uk", "Українська") in i18n.LANGUAGE_CHOICES
    assert i18n.LANGUAGE_CHOICES[0] == ("auto", "Мова системи")
    assert i18n._("Ajustes") == "Налаштування"
    assert i18n._("Pantalla completa") == "Увесь екран"
    assert uk.T.keys() == en.T.keys()
    formatter = string.Formatter()

    def fields(text):
        return sorted((name, spec, conv) for _, name, spec, conv in formatter.parse(text)
                      if name is not None)

    for key, value in uk.T.items():
        assert value.strip() and i18n._(key) == value, key
        assert fields(value) == fields(en.T[key]), key


def test_windows_display_language_takes_precedence(monkeypatch):
    monkeypatch.setattr(winsys, "ui_language", lambda: "uk")
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")
    i18n.set_lang("auto")
    assert i18n.current == "uk"
    assert i18n._("Brillo") == "Яскравість"


def test_ukrainian_locale_and_manual_override(monkeypatch):
    monkeypatch.setattr(winsys, "ui_language", lambda: None)
    monkeypatch.setenv("LC_ALL", "uk_UA.UTF-8")
    i18n.set_lang("auto")
    assert i18n.current == "uk"
    i18n.set_lang("en")
    assert i18n._("Ajustes") == "Settings"
    assert i18n.LANGUAGE_CHOICES[0] == ("auto", "Auto / System")
    i18n.set_lang("es")
    assert i18n._("Ajustes") == "Ajustes"


def test_ukrainian_choice_survives_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(winsys, "ui_language", lambda: "en")
    profile = str(tmp_path / "config.json")
    cfg = Config(profile)
    cfg.set("language", "uk")
    cfg.save()
    i18n.set_lang(Config(profile)["language"])
    assert i18n.current == "uk"
    assert i18n._("Idioma") == "Мова"
