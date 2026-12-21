"""Portable Ambiluz Prism. Live and demo instances use independent local IPC."""

import argparse
import getpass
import json
import os
from pathlib import Path
import re
import signal
import sys
import time

from . import __version__


MODES = ("sync", "flow", "mono", "music", "race")
MAX_REQUEST = 2048


def _user():
    try:
        user = getpass.getuser()
    except (KeyError, OSError, ImportError):
        user = "user"
    return "".join(c for c in user if c.isalnum())


def _instance_name(demo=False):
    return "ambiluz-studio-" + ("demo-" if demo else "live-") + _user()


def parse_args(argv):
    ap = argparse.ArgumentParser(prog="ambiluz-prism", allow_abbrev=False,
                                 description="Ambiluz Prism for Windows")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", help="synthetic gradient and simulated LEDs")
    mode.add_argument("--live", action="store_true", help="require live output and refuse a legacy conflict")
    mode.add_argument("--self-check", action="store_true", help="run the GUI and simulation offscreen")
    action = ap.add_mutually_exclusive_group()
    action.add_argument("--show", action="store_true", help="show the running window")
    action.add_argument("--minimized", action="store_true", help="start hidden in the system tray")
    action.add_argument("--quit", action="store_true", help="close only the selected Prism instance")
    action.add_argument("--status", action="store_true", help="query the selected Prism instance as JSON")
    action.add_argument("--replay-blink", metavar="FILE", help="replay a saved LED trace offline")
    power = ap.add_mutually_exclusive_group()
    for opt in ("on", "off", "toggle"):
        power.add_argument("--" + opt, action="store_true")
    ap.add_argument("--mode", choices=MODES)
    ap.add_argument("--sync-region", choices=("auto", "movie", "full"))
    ap.add_argument("--version", action="version", version=f"Ambiluz Prism {__version__}")
    ap.add_argument("--brightness", type=int)
    ap.add_argument("--color", help="hex color, e.g. ff8800")
    ap.add_argument("--protection", choices=("on", "off"), help="toggle flicker protection")
    ap.add_argument("--verify-blink", action="store_true", help="fail on replay drift after warm-up")
    args = ap.parse_args(argv)
    if args.verify_blink and not args.replay_blink:
        ap.error("--verify-blink requires --replay-blink")
    if args.color is not None and not re.fullmatch(r"#?[a-fA-F0-9]{6}", args.color):
        ap.error("--color expects six hexadecimal digits")
    if args.self_check and (args.status or args.quit or args.replay_blink or args.show or args.minimized):
        ap.error("--self-check runs by itself")
    return args


def commands_from(args):
    cmd = {}
    if args.on:
        cmd["power"] = True
    if args.off:
        cmd["power"] = False
    if args.toggle:
        cmd["toggle"] = True
    if args.mode:
        cmd.update(mode=args.mode, power=True)
    if args.sync_region:
        cmd["sync_region"] = args.sync_region
        if not args.mode:
            cmd.update(mode="sync", power=True)
    if args.brightness is not None:
        cmd["brightness"] = max(0, min(100, args.brightness))
    if args.color:
        cmd.update(mono_color="#" + args.color.lstrip("#").lower(), mode="mono", power=True)
    if args.protection is not None:
        cmd["sync_protection"] = args.protection == "on"
    if args.quit:
        cmd["quit"] = True
    return cmd


def apply_commands(cfg, cmd):
    """Accept only known UI settings from the local command channel."""
    if cmd.get("sync_region") in ("auto", "movie", "full"):
        cfg.select_sync_region(cmd["sync_region"])
    if cmd.get("mode") in MODES:
        cfg.set("mode", cmd["mode"])
    for key in ("power", "sync_protection"):
        if type(cmd.get(key)) is bool:
            cfg.set(key, cmd[key])
    if type(cmd.get("brightness")) is int and 0 <= cmd["brightness"] <= 100:
        cfg.set("brightness", cmd["brightness"])
    color = cmd.get("mono_color")
    if isinstance(color, str) and re.fullmatch(r"#[a-fA-F0-9]{6}", color):
        cfg.set("mono_color", color)
    if cmd.get("toggle") is True:
        cfg.set("power", not cfg["power"])


def _use_demo(args):
    # A status / quit command has an explicit target, even while legacy runs.
    if args.status or args.quit:
        return args.demo
    if args.demo or args.self_check:
        return True
    from .winsys import legacy_running
    if not legacy_running(_user()):
        return False
    if args.live:
        raise RuntimeError("Legacy Ambiluz is active. Use --demo or close the legacy app first.")
    return True


def _status(engine, hotkey=None):
    from .profiles import current_profile
    cfg = engine.cfg
    device = engine.dev
    capture = engine.capture
    frame = engine.preview_frame
    return {
        "build": __version__, "application": "Ambiluz Prism", "running": True,
        "demo": engine.demo, "simulated": engine.demo, "paused": engine.paused,
        "device": engine.device_msg, "model": engine.effective_model(),
        "leds": engine.layout.n if engine.layout else 0, "output_type": cfg["output_type"],
        "profile": current_profile(cfg), "power": cfg["power"], "mode": cfg["mode"],
        "brightness": cfg["brightness"], "brightness_limit": cfg["brightness_limit"],
        "sync_region": cfg["sync_region"], "active_sync_region": engine.active_sync_region,
        "sync_sampling": cfg["sync_sampling"], "active_sampling": engine.active_sampling,
        "anime_depth": cfg["anime_depth"], "sampling_reason": engine.sampling_reason,
        "auto_view": dict(engine.auto_view), "sync_protection": bool(cfg["sync_protection"]),
        "sync_smooth_enabled": bool(cfg["sync_smooth_enabled"]),
        "fps": round(engine.actual_fps, 1), "error": engine.error,
        "diagnostics": dict(engine.diag), "metrics": engine.metrics.snapshot(),
        "blink_hotkey": hotkey.shortcut if hotkey else None,
        "blink_buffer": engine.blink.stats(),
        "short_packets_permitted": engine.short_packets_permitted(),
        "serial_frames": {"full": device.full_frames, "short": device.short_frames,
                          "bytes": device.wire_bytes, "write_seconds": device.write_seconds}
                         if device else None,
        "capture": [capture.state, capture.message, capture.frame_count],
        "frame": None if frame is None else [list(frame.shape), float(frame.mean())],
        "audio": [engine.audio.state, engine.audio.message],
        "locked": engine.locked, "sleeping": engine.sleeping,
    }


def _request(name, args):
    """Return an exit code after forwarding to Studio, or None to start a new one."""
    from PySide6.QtNetwork import QLocalSocket
    s = QLocalSocket()
    s.connectToServer(name)
    if not s.waitForConnected(250):
        if args.status:
            print(json.dumps({"application": "Ambiluz Prism", "running": False, "demo": args.demo}))
        return 0 if args.status or args.quit else None
    try:
        if args.status:
            msg = {"status": True}
        elif args.quit:
            msg = {"quit": True}
        else:
            msg = commands_from(args)
            if args.show or (not msg and not args.minimized):
                msg["show"] = True
        s.write((json.dumps(msg) + "\n").encode())
        s.flush()
        if s.bytesToWrite() and not s.waitForBytesWritten(500):
            return 1
        if args.status:
            while not s.canReadLine():
                if not s.waitForReadyRead(1200):
                    return 1
            print(bytes(s.readLine()).decode("utf8").strip())
        return 0
    finally:
        s.disconnectFromServer()


def _serve(server, engine, win, hotkey, quit_app):
    def accept():
        while server.hasPendingConnections():
            socket = server.nextPendingConnection()
            socket.setReadBufferSize(MAX_REQUEST)
            socket.disconnected.connect(socket.deleteLater)

            def read(s=socket):
                if not s.canReadLine():
                    if s.bytesAvailable() >= MAX_REQUEST:
                        s.abort()
                    return
                try:
                    msg = json.loads(bytes(s.readLine()).decode("utf8"))
                    if not isinstance(msg, dict):
                        return
                    if msg.get("status") is True:
                        s.write((json.dumps(_status(engine, hotkey)) + "\n").encode())
                        s.flush()
                    elif msg.get("quit") is True:
                        quit_app()
                    else:
                        apply_commands(engine.cfg, msg)
                        win.refresh()
                        if msg.get("show") is True:
                            win.show_raise()
                except (ValueError, RecursionError):
                    pass
                finally:
                    s.disconnectFromServer()

            socket.readyRead.connect(read)
            read()

    server.newConnection.connect(accept)
    accept()


def _self_check(app, engine, win):
    """Exercise the actual Qt window and threaded engine, without a tray or IPC."""
    def wait_until(condition):
        deadline = time.monotonic() + 4
        while not condition() and engine.is_alive() and not engine.error and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        return condition()

    ready = wait_until(lambda: engine.capture.frame_count >= 4)
    engine.set_paused(True)
    paused = wait_until(lambda: engine.paused and engine.capture.state == "idle")
    start = engine.capture.frame_count
    engine.set_paused(False)
    resumed = wait_until(lambda: engine.capture.frame_count >= start + 12 and engine.actual_fps > 0)
    win.refresh()
    win._tick()
    summary = _status(engine)
    summary["pause_checked"] = bool(ready and paused and resumed and not engine.paused)
    summary["window"] = win.windowTitle()
    passed = (summary["pause_checked"] and not win.isVisible() and not engine.error
              and summary["frame"] and summary["frame"][0] == [66, 160, 3]
              and summary["serial_frames"] and summary["serial_frames"]["full"] >= 10
              and summary["leds"] == 93 and engine.demo and engine._watcher is None)
    summary["self_check"] = bool(passed)
    print(json.dumps(summary))
    return 0 if passed else 1


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.replay_blink:
        from .blink import replay_file
        try:
            summary = replay_file(args.replay_blink, protection=args.protection)
        except (OSError, ValueError, OverflowError, RecursionError) as exc:
            print(f"Invalid blink trace: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(summary))
        return int(args.verify_blink and (not summary["checked"] or summary["different"] > 0))
    try:
        demo = _use_demo(args)
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 3
    if args.status or args.quit:
        from PySide6.QtCore import QCoreApplication
        app = QCoreApplication(sys.argv[:1])
        return _request(_instance_name(demo), args)
    if args.self_check:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"

    from . import i18n, winsys
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtNetwork import QLocalServer
    from PySide6.QtWidgets import QApplication

    winsys.set_app_id(demo)
    QApplication.setDesktopFileName("ambiluz-studio-demo" if demo else "ambiluz-studio")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Ambiluz Prism Demo" if demo else "Ambiluz Prism")
    app.setQuitOnLastWindowClosed(False)
    server = None
    if not args.self_check:
        name = _instance_name(demo)
        forwarded = _request(name, args)
        if forwarded is not None:
            return forwarded
        server = QLocalServer()
        server.setSocketOptions(QLocalServer.UserAccessOption)
        if not server.listen(name):
            print("Could not claim the Prism instance channel.", file=sys.stderr)
            return 1

    if demo:
        from .demo import DemoConfig, DemoEngine
        cfg = DemoConfig()
    else:
        from .config import Config
        cfg = Config(str(Path(__file__).resolve().parents[1] / "profile" / "config.json"))
    i18n.set_lang(cfg["language"])
    from .gui import ICON_PATH, STYLE, MainWindow, dark_palette
    app.setStyle("Fusion")
    app.setPalette(dark_palette())
    app.setStyleSheet(STYLE)
    app.setWindowIcon(QIcon(ICON_PATH))
    if not args.self_check:
        apply_commands(cfg, commands_from(args))
    if demo:
        engine = DemoEngine(cfg, self_check=args.self_check)
    else:
        from .engine import Engine
        engine = Engine(cfg)

    quitting = False

    def do_quit():
        nonlocal quitting
        if quitting:
            return
        quitting = True
        if server is not None:
            server.close()
        engine.shutdown()
        app.quit()

    class HiddenWindow(MainWindow):
        def _make_tray(self):
            self.tray = None

    win = (HiddenWindow if args.self_check else MainWindow)(cfg, engine, do_quit)
    hotkey = None
    if demo:
        win.set_blink_hotkey(False, None)
        if "DEMO" not in win.windowTitle().upper() and "ДЕМО" not in win.windowTitle().upper():
            win.setWindowTitle("DEMO · " + win.windowTitle())
    else:
        from .blink_hotkey import BlinkHotkey
        hotkey = BlinkHotkey(app, win.mark_blink)
        win.set_blink_hotkey(hotkey.registered, hotkey.shortcut)

    engine.start()
    try:
        if args.self_check:
            return _self_check(app, engine, win)
        _serve(server, engine, win, hotkey, do_quit)
        if not args.minimized or win.tray is None:
            win.show()
        signal.signal(signal.SIGINT, lambda *_: do_quit())
        signal.signal(signal.SIGTERM, lambda *_: do_quit())
        keep = QTimer()
        keep.timeout.connect(lambda: None)
        keep.start(300)
        app.aboutToQuit.connect(do_quit)
        return app.exec()
    finally:
        do_quit()


if __name__ == "__main__":
    sys.exit(main())
