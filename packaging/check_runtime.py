r"""Offline smoke test. Invoke with runtime\python.exe -B -X utf8.

No Ambiluz instance, visible widgets, device discovery, serial connection,
screen capture, recording, network calls or persistent settings.
"""
from __future__ import annotations

import importlib.metadata
from pathlib import Path
import os
import subprocess
import sys
from types import ModuleType


def check_paths(root: Path) -> None:
    assert sys.flags.isolated and sys.flags.no_site and sys.flags.ignore_environment
    expected = [root, root/"DLLs", root/"Lib", root/"Lib"/"site-packages", root.parent/"src"]
    assert [Path(p).resolve() for p in sys.path] == expected, sys.path
    assert not (expected[3]/"ambiluz").exists()
    assert (root/"pythonw.exe").is_file()
    assert (root/"LICENSE.txt").is_file()


def check_packages() -> None:
    import serial
    import pytest
    import numpy as np
    import cffi
    import pycparser
    import comtypes
    # DXcam normally enumerates adapters immediately in DXFactory.__init__.
    discovery = ModuleType("dxcam.util.io")
    discovery.enum_dxgi_adapters = lambda: []
    discovery.get_output_metadata = lambda: {}
    sys.modules[discovery.__name__] = discovery
    import dxcam
    from dxcam.processor import _numpy_kernels
    assert callable(dxcam.create)
    assert serial.VERSION and pytest.__version__ and _numpy_kernels.__file__
    assert cffi.FFI().sizeof("char") == 1 and pycparser.__version__ and comtypes.__version__
    assert np.array([1, 2, 3], dtype=np.uint8).mean() == 2
    # Import SoundCard in a fresh process so it can initialize its own COM apartment.
    subprocess.run([sys.executable, "-B", "-X", "utf8", "-c",
                    "import soundcard; assert callable(soundcard.default_speaker)"],
                   check=True, timeout=30)


def check_widgets(root: Path) -> None:
    from PySide6 import QtCore, QtGui, QtWidgets, QtNetwork, QtSvg, QtTest
    app = QtWidgets.QApplication([])
    assert app.platformName() == "offscreen"
    plugins = root/"Lib"/"site-packages"/"PySide6"/"plugins"
    assert plugins in [Path(p).resolve() for p in app.libraryPaths()], app.libraryPaths()
    assert (plugins/"platforms"/"qwindows.dll").is_file()
    assert QtNetwork.QLocalServer and QtNetwork.QLocalSocket and QtTest.QTest
    assert QtSvg.QSvgRenderer(b'<svg xmlns="http://www.w3.org/2000/svg" width="4" height="4"/>').isValid()
    formats = set(map(bytes, QtGui.QImageReader.supportedImageFormats()))
    assert {b"png", b"ico", b"svg", b"jpeg"} <= formats, formats
    button = QtWidgets.QPushButton("Проверка")
    button.setCheckable(True)
    button.click()
    assert button.isChecked() and not button.isVisible()
    button.deleteLater()
    app.processEvents()
    app.quit()


def main() -> None:
    if not sys.flags.dont_write_bytecode or sys.flags.optimize:
        raise SystemExit("Use runtime\\python.exe -B -X utf8 without -O.")
    root = Path(sys.executable).resolve().parent
    check_paths(root)
    for key in list(os.environ):
        if key.startswith(("QT_", "QML")):
            os.environ.pop(key)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["PATH"] = os.path.join(os.environ["SystemRoot"], "System32")
    check_packages()
    check_widgets(root)
    for name in ("PySide6_Essentials", "numpy", "pyserial", "dxcam", "SoundCard", "pytest"):
        print(name, importlib.metadata.version(name))
    print("OK: private import paths, dependencies, mock DXcam discovery and hidden Qt widget")


if __name__ == "__main__":
    main()
