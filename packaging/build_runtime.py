r"""Assemble the private Windows x64 Python runtime from a local, populated venv.

Run with that venv's 64-bit CPython 3.12 on Windows, for example from the
project root:
  ..\ambiluz-env\Scripts\python.exe -I -B -X utf8 packaging\build_runtime.py
  packaging\runtime\python.exe -B -X utf8 packaging\check_runtime.py

The default output is a fresh packaging/runtime. An optional single argument
names a different fresh sibling. For distribution put runtime beside src.
No installer, downloads, user-site packages or files from the Ambiluz wheel.
"""
from __future__ import annotations

import argparse
import importlib.metadata as metadata
import os
from pathlib import Path
import shutil
import struct
import sys


HERE = Path(__file__).resolve().parent
BASE = Path(sys.base_prefix).resolve()
SITE = Path(sys.prefix).resolve() / "Lib" / "site-packages"
PACKAGES = {
    "PySide6_Essentials": "6.12.1", "shiboken6": "6.12.1",
    "numpy": "2.5.5", "pyserial": "3.5", "dxcam": "0.3.0",
    "comtypes": "1.5.0", "SoundCard": "0.4.6", "cffi": "2.1.1",
    "pycparser": "3.12", "pytest": "9.2.0", "colorama": "0.4.6",
    "iniconfig": "2.3.1", "packaging": "26.4", "pluggy": "1.7.0",
    "Pygments": "2.21.0",
}
QT_MODULES = ("Core", "Gui", "Network", "Svg", "Test", "Widgets")
QT_FILES = {
    "PySide6/pyside6.abi3.dll",
    *("PySide6/Qt" + mod + ".pyd" for mod in QT_MODULES),
    *("PySide6/Qt6" + mod + ".dll" for mod in QT_MODULES),
    *("PySide6/plugins/" + plugin + ".dll" for plugin in (
        "platforms/qwindows", "platforms/qoffscreen", "platforms/qminimal",
        "styles/qmodernwindowsstyle", "iconengines/qsvgicon",
        "imageformats/qgif", "imageformats/qico", "imageformats/qjpeg",
        "imageformats/qsvg", "imageformats/qwebp",
    )),
}
CPP_DLLS = ("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll",
            "msvcp140_codecvt_ids.dll", "concrt140.dll")
OMIT_STDLIB = {
    "site-packages", "ensurepip", "venv", "idlelib", "tkinter", "turtledemo",
    "turtle.py", "test", "tests", "lib2to3", "__pycache__", "sitecustomize.py",
    "usercustomize.py", "distutils",
}
PYSERIAL_NOTICE = """pySerial 3.5
Copyright (c) 2001-2020 Chris Liechti <cliechti@gmx.net>
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice,
   this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.
3. Neither the name of the copyright holder nor the names of its contributors
   may be used to endorse or promote products derived from this software
   without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE
LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.
"""


def include(rel: Path) -> bool:
    if rel.is_absolute() or rel.drive or ".." in rel.parts or "__pycache__" in rel.parts:
        return False
    top = rel.parts[0]
    if top.endswith(".dist-info"):
        return (rel.name in {"METADATA", "WHEEL", "top_level.txt"}
                or rel.parts[1] == "licenses" or rel.name.startswith("LICENSE"))
    if top == "PySide6":
        return (rel.as_posix() in QT_FILES or
                (rel.suffix == ".py" and (len(rel.parts) == 2 or rel.parts[1] == "support")))
    if top == "shiboken6":
        return len(rel.parts) == 2 and (rel.suffix in (".py", ".pyd") or
                                        rel.name == "shiboken6.abi3.dll")
    if "tests" in rel.parts or "test" in rel.parts or rel.parts[:2] == ("comtypes", "gen"):
        return False
    if top == "numpy" and ("include" in rel.parts or "_tests." in rel.name):
        return False
    if top == "soundcard":
        return rel.name in {"__init__.py", "mediafoundation.py", "mediafoundation.py.h"}
    return rel.suffix in {".py", ".pyd", ".dll", ".cfg", ".h"}


def copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def copy_python(out: Path) -> None:
    for name in ("python.exe", "pythonw.exe", "python3.dll", "python312.dll",
                 "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt"):
        copy(BASE / name, out / name)
    for f in (BASE / "DLLs").iterdir():
        if (f.suffix in {".pyd", ".dll"} and not f.name.startswith(("_test", "tk", "tcl"))
                and f.name not in {"_ctypes_test.pyd", "_tkinter.pyd", "_msi.pyd"}):
            copy(f, out / "DLLs" / f.name)
    for folder, dirs, files in os.walk(BASE / "Lib"):
        dirs[:] = [name for name in dirs if name not in OMIT_STDLIB]
        for name in files:
            if name.endswith(".py") and name not in OMIT_STDLIB:
                f = Path(folder) / name
                copy(f, out / f.relative_to(BASE))
    # Match both python.exe and pythonw.exe without site, registry or PYTHONPATH.
    (out / "python312._pth").write_text(
        ".\nDLLs\nLib\nLib\\site-packages\n..\\src\n", encoding="ascii"
    )
    (out / "qt.conf").write_text(
        "[Paths]\nPrefix=Lib/site-packages/PySide6\nPlugins=plugins\n", encoding="ascii"
    )


def copy_packages(out: Path, dists: list[metadata.Distribution]) -> None:
    dest = out / "Lib" / "site-packages"
    for dist in dists:
        for entry in dist.files or ():
            rel = Path(entry)
            if not include(rel):
                continue
            f = Path(entry.locate()).resolve(strict=True)
            if not f.is_relative_to(SITE):
                raise ValueError(f"Unexpected source location for {rel}")
            copy(f, dest / rel)
    for rel in QT_FILES:
        if not (dest / rel).is_file():
            raise FileNotFoundError(rel)
    # One app-local copy for Qt and Shiboken. No system redistributable install.
    for name in CPP_DLLS:
        copy(SITE / "PySide6" / name, out / name)


def notices(out: Path, dists: list[metadata.Distribution]) -> None:
    folder = out / "LICENSES"
    copy(HERE.parent / "src" / "LICENSE", folder / "GPL-3.0.txt")
    (folder / "pySerial-BSD-3-Clause.txt").write_text(PYSERIAL_NOTICE, encoding="utf-8")
    lines = [
        "Ambiluz Studio | private Windows x64 runtime",
        f"CPython {sys.version.split()[0]} | LICENSE.txt (including bundled components)",
        "Microsoft Visual C++ runtime DLLs supplied with CPython and Qt for Windows.",
        "Wheel metadata and upstream notices are under Lib/site-packages/*.dist-info/",
        "including the licenses/ directories. See also LICENSES/pySerial-BSD-3-Clause.txt.",
        "Qt, Qt for Python and Shiboken are separate, replaceable dynamic libraries.",
        "The GPL v3 text is in LICENSES/GPL-3.0.txt. Qt source archives are at",
        "https://download.qt.io/archive/qt/ and https://download.qt.io/official_releases/QtForPython/",
        "Qt for Python source  https://code.qt.io/cgit/pyside/pyside-setup.git/",
        "Qt modules  qtbase, qtsvg, qtimageformats",
        "This bundle contains Python module sources and native binaries, not the",
        "complete C/C++ source archives of its third-party runtime dependencies.",
        "",
    ]
    for dist in dists:
        meta = dist.metadata
        licence = meta.get("License-Expression") or meta.get("License") or "see wheel notices"
        lines.append(f"{dist.name} {dist.version} | {licence.splitlines()[0]}")
        lines.append(f"https://pypi.org/project/{dist.name}/{dist.version}/")
    (out / "THIRD_PARTY.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", nargs="?", default="runtime")
    name = parser.parse_args().name
    if (sys.platform != "win32" or sys.version_info[:2] != (3, 12)
            or struct.calcsize("P") != 8 or BASE == Path(sys.prefix).resolve()):
        parser.error("Use a local Windows x64 CPython 3.12 virtual environment.")
    out = (HERE / name).resolve()
    if Path(name).name != name or out.parent != HERE or out.exists():
        parser.error("Output must be a fresh directory name in packaging/.")
    dists = []
    for name, version in PACKAGES.items():
        dist = metadata.distribution(name)
        if (dist.version != version or not dist.files or
                Path(dist.locate_file("")).resolve() != SITE):
            parser.error(f"Expected local wheel {name}=={version}")
        dists.append(dist)
    out.mkdir()
    copy_python(out)
    copy_packages(out, dists)
    notices(out, dists)
    files = [p for p in out.rglob("*") if p.is_file()]
    print(f"Built {out.name} with {len(files)} files, {sum(p.stat().st_size for p in files)/2**20:.1f} MiB")


if __name__ == "__main__":
    main()
