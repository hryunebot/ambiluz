"""Tests are offline by default, including a simulated lock/unlock or COM loss."""
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"

import pytest


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    import serial
    from ambiluz.capture import ScreenCapture
    from ambiluz.audio import AudioCapture
    from ambiluz.engine import Engine

    def forbidden(*args, **kwargs):
        raise AssertionError("Real I/O is disabled during Studio tests")

    monkeypatch.setattr(serial, "Serial", forbidden)
    monkeypatch.setattr(ScreenCapture,"start",forbidden)
    monkeypatch.setattr(AudioCapture,"start",forbidden)
    monkeypatch.setattr(Engine,"_subscribe_power_events",lambda self:None)
