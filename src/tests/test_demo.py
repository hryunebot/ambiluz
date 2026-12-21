"""Portable instance routing, passive legacy check and isolated Studio simulation."""

import json
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest.mock import Mock
import uuid

import pytest

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from ambiluz import __main__ as entry, winsys


def test_no_hardware_probe_or_alternate_profile():
    for args in [["--probe"], ["--config-dir", "somewhere"], ["--live", "--demo"]]:
        with pytest.raises(SystemExit):
            entry.parse_args(args)


def test_status_and_quit_always_target_the_selected_studio_pipe(monkeypatch):
    legacy = Mock(side_effect=AssertionError("Unexpected legacy pipe check"))
    monkeypatch.setattr(winsys, "legacy_running", legacy)
    monkeypatch.setattr(entry, "_user", lambda: "IsolatedTest")
    for cmd in ("--status", "--quit"):
        for opts, demo in [([], False), (["--live"], False), (["--demo"], True)]:
            assert entry._use_demo(entry.parse_args([cmd, *opts])) is demo
    assert entry._instance_name(False) == "ambiluz-studio-live-IsolatedTest"
    assert entry._instance_name(True) == "ambiluz-studio-demo-IsolatedTest"
    assert entry._use_demo(entry.parse_args(["--self-check"]))
    assert entry._use_demo(entry.parse_args(["--demo"]))
    legacy.assert_not_called()


def test_automatic_demo_and_live_refusal(monkeypatch):
    monkeypatch.setattr(winsys, "legacy_running", lambda _: True)
    assert entry._use_demo(entry.parse_args([]))
    assert entry.main(["--live"]) == 3
    monkeypatch.setattr(winsys, "legacy_running", lambda _: False)
    assert not entry._use_demo(entry.parse_args([]))
    assert not entry._use_demo(entry.parse_args(["--live"]))


@pytest.mark.parametrize("found,error,busy", [
    (True, 0, True), (False, 2, False), (False, 3, False),
    (False, 5, True), (False, 121, True), (False, 231, True),
])
def test_passive_windows_check(monkeypatch, found, error, busy):
    wait = Mock(return_value=found)
    monkeypatch.setattr(winsys.ctypes, "WinDLL", lambda *a, **kw: SimpleNamespace(WaitNamedPipeW=wait))
    monkeypatch.setattr(winsys.ctypes, "get_last_error", lambda: error)
    assert winsys.legacy_running("Synthetic") is busy
    wait.assert_called_once_with(r"\\.\pipe\ambiluz-Synthetic", 1)


def _guard_io():
    """Fail if the test opens a real capture source, port, network output or hotkey."""
    from ambiluz import audio, blink_hotkey, capture, config, device, outputs, transport

    def forbidden(*args, **kwargs):
        raise AssertionError("Real I/O in demo")

    device.SerialDevice.open = device.list_ports = transport.list_ports = forbidden
    audio.AudioCapture.start = audio.list_sources = forbidden
    capture.ScreenCapture.start = capture.monitors = forbidden
    outputs.open_output = blink_hotkey.BlinkHotkey = forbidden
    winsys.SessionWatcher = config.Config.save = forbidden


def _isolated_child(token, argv):
    # A unique name prevents tests from opening any installed instance's endpoint.
    assert token.startswith("StudioTest") and len(token) == 42
    entry._user = lambda: token
    if "--status" in argv or "--quit" in argv:
        return entry.main(argv)
    _guard_io()
    return entry.main(argv)


def _command(token, *args):
    return [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), token, *args]


def _test_env(tmp_path):
    return dict(cwd=ROOT, env=dict(os.environ, QT_QPA_PLATFORM="offscreen",
                                  AMBILUZ_CONFIG_DIR=str(tmp_path / "wrong-profile")),
                capture_output=True, encoding="utf8", errors="replace", timeout=20)


def test_self_check_has_no_real_io(tmp_path):
    pytest.importorskip("PySide6")
    profile = ROOT / "profile" / "config.json"
    before = profile.read_bytes() if profile.exists() else None
    cp = subprocess.run(_command("StudioTest" + uuid.uuid4().hex, "--self-check"), **_test_env(tmp_path))
    assert cp.returncode == 0, cp.stdout + cp.stderr
    result = json.loads(cp.stdout)
    assert result["demo"] and result["simulated"] and result["self_check"] and result["pause_checked"]
    assert result["frame"][0] == [66, 160, 3] and result["capture"][2] >= 10
    assert result["serial_frames"]["full"] >= 10 and result["leds"] == 93
    assert result["metrics"]["p50_ms"] is not None and not result["error"]
    assert result["blink_hotkey"] is None
    assert (profile.read_bytes() if profile.exists() else None) == before
    assert not (tmp_path / "wrong-profile").exists()


def test_separate_studio_pipes_and_legacy_fallback(tmp_path):
    pytest.importorskip("PySide6")
    token = "StudioTest" + uuid.uuid4().hex
    opts = _test_env(tmp_path)
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtNetwork import QLocalServer

    # Exact legacy naming on a random user token, with no real client.
    # The plain Studio entry must detect occupancy without sending a message.
    app = QCoreApplication.instance() or QCoreApplication([])
    legacy = QLocalServer()
    legacy.setSocketOptions(QLocalServer.UserAccessOption)
    assert legacy.listen("ambiluz-" + token)
    assert winsys.legacy_running(token)

    def request(*args):
        reply = subprocess.run(_command(token, *args), **opts)
        assert reply.returncode == 0, reply.stdout + reply.stderr
        return json.loads(reply.stdout) if "--status" in args else None

    with subprocess.Popen(_command(token), cwd=ROOT, env=opts["env"],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          encoding="utf8", errors="replace") as child:
        try:
            deadline = time.monotonic() + 12
            while True:
                if child.poll() is not None:
                    pytest.fail("Studio failed at launch: " + child.stderr.read())
                status = request("--demo", "--status")
                if status["running"] and status["capture"][2] >= 2:
                    break
                assert time.monotonic() < deadline, status
                time.sleep(.08)
            assert status["demo"] and status["model"] == "SKA134"
            assert not request("--status")["running"]
            request("--quit")
            assert request("--demo", "--status")["running"]
            request("--demo", "--quit")
            assert child.wait(timeout=5) == 0, child.stderr.read()
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=5)
    app.processEvents()
    assert not legacy.hasPendingConnections()
    legacy.close()
    assert not winsys.legacy_running(token)
    assert not (tmp_path / "wrong-profile").exists()


if __name__ == "__main__":
    sys.exit(_isolated_child(sys.argv[1], sys.argv[2:]))
