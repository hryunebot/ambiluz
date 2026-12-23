<div align="center">

<img src="src/ambiluz/icon.svg" width="110" alt="Ambiluz logo">

# Ambiluz Prism

[Українська](README.md) · **English**

**Ambilight-style backlight for Skydimo monitor strips on Windows, tuned for the SKA134.**

[![License: GPL v3](https://img.shields.io/badge/license-GPL--3.0-blue.svg)](LICENSE)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011%20x64-0078d4?logo=windows&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.12-3776ab?logo=python&logoColor=white)

</div>

> **This is a fork** of [SrNoelll/skydimo-windows](https://github.com/SrNoelll/skydimo-windows) (Ambiluz 1.0.0 by Noel Alarcón),
> GPL-3.0-or-later. Not affiliated with the original author or with Skydimo. What changed: [CHANGES.md](CHANGES.md).
> The previous 1.0.0+hryu fork is kept at tag [`v1.0.0-hryu4`](https://github.com/hryunebot/ambiluz/tree/v1.0.0-hryu4).

## Download

- **Portable build (Windows x64, Python runtime included):** [Ambiluz-Prism-2.0.6-r4.zip](https://github.com/hryunebot/ambiluz/raw/releases/Ambiluz-Prism-2.0.6-r4.zip)
  (42 MB, branch `releases`; SHA-256 `8ac1213366e68824e47d643f21d47b53d944a450a457d06ea52bb317755f7fc1`).
  Unpack the folder anywhere writable and run `Start.cmd`. No installation, no admin rights, no autostart.
  `Demo.cmd` opens the interface with a synthetic picture and a simulated strip; the screen and COM port stay untouched.
- **This repository** is the source: the same files as the portable build without `runtime\`.
- Also mirrored on [the download page](https://reddit-tagger.reddit-tagger-server.workers.dev/ambiluz/).

Close the official Skydimo app first: only one program can own the strip's COM port.

The interface follows the Windows language; change it under Settings → System → Language and restart.

**The bundled profile is neutral:** the model and port are detected automatically, but strip direction and white balance have to be
set once in the setup wizard. When updating, copy `src\profile\config.json` from the old folder to the new one.

Full user guide (Russian): [README-RU.txt](README-RU.txt). Developer notes: [SOURCE-RU.txt](SOURCE-RU.txt),
benchmarks: [bench/README.md](bench/README.md).

## New in 2.0.6

- **Faster response to window changes.** When a window is maximized or minimized, or a photo opens on top, the strip holds the previous
  color for less time. In simulation (30 fps, half-screen window being maximized) half of the color change takes 100 ms instead of 200.
- **Click-to-light LED test** in *LED placement*: click an LED on the diagram and it stays lit while selected. Seven preset colors plus any RGB.
- Neighboring LEDs no longer slow each other down when coming out of a dark scene.

## Features

- **LED placement** editor: drag LEDs on the diagram to where they are actually glued, and colors are sampled from those spots.
  Rear view, even spacing per side and undo are included.
- **Zone colors**: the strip's colors are shown per screen side, with the LED number and RGB on hover.
- **Auto → Sites…** picks *Anime* or *Edges* sampling from the domain in the visible address bar of the active Opera window
  (Windows UI Automation) and from local rules (up to 100 of your own). Unknown domains get *Edges*. Addresses, titles
  and history are not stored or logged, and no network requests are made.
- *Anime* sampling weights each inner band toward the picture edge, so static frames and subtitles do not tint the whole scene.
- *Video calibration* (button at the top left or Alt+V) compares a phone recording of the screen and the wall to suggest per-hue corrections (needs a local FFmpeg).
- A setup wizard, four screen profiles (Stable, Cinema, Games, Manual), calibration import/export, live diagnostics and
  a "It blinked!" tray button that saves the last five seconds of zone colors and sent bytes for offline replay.

Not yet verified with the new version: a live Opera session and the physical strip.

## Run from source

```powershell
python -m pip install -r requirements.txt
cd src
python -B -X utf8 -m ambiluz            # the app
python -B -X utf8 -m ambiluz --self-check
$env:PYTHONPATH = "."
python -B -X utf8 -m pytest -W error -q -p no:cacheprovider tests
```

Windows x64 and CPython 3.12. `packaging/build_runtime.py` builds the portable runtime.

## License

GPL-3.0-or-later, see [LICENSE](LICENSE). Model names are used only to describe compatibility.
