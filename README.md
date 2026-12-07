<div align="center">

<img src="ambiluz/icon.svg" width="110" alt="Ambiluz logo">

# Ambiluz — Skydimo for Windows

**A faster, lighter app for Skydimo monitor backlights.**
Ambilight-style screen sync with GPU capture, music mode, effects and a tray icon. No official app needed.

[![CI](https://github.com/hryunebot/ambiluz/actions/workflows/ci.yml/badge.svg)](https://github.com/hryunebot/ambiluz/actions/workflows/ci.yml)
[![License: GPL v3](https://img.shields.io/badge/license-GPL--3.0-blue.svg)](LICENSE)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078d4?logo=windows&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?logo=python&logoColor=white)

**English** · [Español](docs/README.es.md) · On Linux? → [skydimo-linux](https://github.com/SrNoelll/skydimo-linux)

> **This is a fork** of [SrNoelll/skydimo-windows](https://github.com/SrNoelll/skydimo-windows) by Noel Alarcón,
> with changes for the **SKA134** strip: automatic video zone, 60 fps capture, faster serial output and color balance.
> What changed: [CHANGES.md](CHANGES.md). Same license (GPL-3.0-or-later). Not affiliated with the original author.

<img src="docs/img/demo.gif" width="640" alt="Ambiluz live preview: screen sync, music, flow and light chase">

</div>

---

## ⚡ Install (one line)

Open **PowerShell** and paste:

```powershell
irm https://raw.githubusercontent.com/hryunebot/ambiluz/main/install.ps1 | iex
```

No admin rights needed. The installer finds Python 3.10+ (or offers to install it with `winget`), sets up a private
environment in `%LOCALAPPDATA%\Ambiluz`, adds **Ambiluz** to the Start menu and the `ambiluz` command, and starts it
with Windows (one checkbox to turn it off). Then plug in the strip: it is found automatically.

> **Close the official Skydimo app first** (and remove it from startup): Windows lets only one program use the strip.

<details>
<summary>Other ways to install / uninstall</summary>

**From a ZIP**: unpack it and double-click `INSTALL.cmd`.

**From source**

```powershell
git clone https://github.com/hryunebot/ambiluz.git; cd ambiluz
.\install.ps1                 # options: -NoAutostart, -Yes
```

Or without the installer: `pip install .`, then `ambiluz-gui` (no console window) or `python -m ambiluz`.

**Uninstall** (your settings in `%APPDATA%\Ambiluz` stay)

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/hryunebot/ambiluz/main/install.ps1))) -Uninstall
```

</details>

## ✨ Features

| | |
|---|---|
| 🖥 **Screen sync (Ambilight)** | Full screen, top / bottom / left / right half and **movie mode**. Automatic **black-bar detection**, smoothing, saturation, gamma, depth. Captures with **DXGI Desktop Duplication** on the GPU (~4 ms per frame, works with borderless games) and switches to GDI by itself on setups where DXGI does not work. Any monitor, remembered. |
| 🎵 **Music mode** | Reacts to whatever your PC is playing (**WASAPI loopback**, any output device) or a microphone: **Spectrum, Pulse, VU meter, Ripples, Beat rainbow, Bass**. Rainbow, palette or fixed colors, beat detection, auto-gain. |
| 🌈 **Flow effects** | Rainbow, Gradient, Aurora, Wave, Breathing, Color cycle, Twinkle, Fire — with 13 palettes, speed, size and direction. |
| 🎨 **Solid color** | Color picker + swatches, with Static, Breathing, Heartbeat, Candle and Blink. |
| 🏇 **Light chase (跑马灯)** | Horse race, Marquee, Comet, Scanner, Blocks. |
| 🔌 **Plug & play** | Auto-detects the COM port and the **model** (asks the controller), reconnects if unplugged or after sleep. |
| 🛠 **Calibration** | "Identify sides", LED-by-LED sweep and RGB tests; direction, offset, color order, white balance, FPS. Custom layouts for any LED count. |
| 🧰 **Windows integration** | Tray icon, **starts with Windows by default**, lights off when you lock the PC, the screen turns off or the PC sleeps, smooth fades, single instance, CLI. ~13 % of one CPU core while syncing. |
| 🌍 **6 languages** | English, Español, 简体中文, 日本語, Русский, Français (follows Windows, or pick it in Settings). |

## 📸 Screenshots

| Screen sync | Music |
|---|---|
| ![Screen sync](docs/img/01-sync.png) | ![Music](docs/img/02-music.png) |
| **Flow** | **Light chase** |
| ![Flow](docs/img/03-flow.png) | ![Light chase](docs/img/04-race.png) |
| **Solid color** | **Settings & calibration** |
| ![Solid color](docs/img/05-mono.png) | ![Settings](docs/img/06-settings.png) |

## 🔦 Supported hardware

Skydimo USB LED strips and light bars with the **CH340 USB-serial controller** (`1a86:7523`). The model is detected
automatically:

| Series | Models (LEDs) |
|---|---|
| Monitor, 3 sides (SK01) | **SK0121** (51) · **SK0124** (54) · **SK0127** (65) · **SK0132** (77) · **SK0134** (71) · **SK0149** (107) |
| Monitor, 3 sides (SKA1) | **SKA124** (70) · **SKA127** (81) · **SKA132** (95) · **SKA134** (93) |
| Monitor, 4 sides (SK0L) | **SK0L21** (76) · **SK0L24** (80) · **SK0L27** (96) · **SK0L32** (114) · **SK0L34** (112) |
| Light bars | **SK0201** (40) · **SK0202** (60) · **SK0204** (50) |
| Lamps / strips | **SK0F01** (58) · **SK0F02** (50) · **SK0402** (72) · **SK0403** (96) |

Unknown model? It still works with a custom layout (Settings → Model → Custom). Please
[open an issue](https://github.com/hryunebot/ambiluz/issues/new?template=new_model.yml) so it can be added.

> Tested on Windows 11 with an SK0127 and two monitors on different GPUs.

## ⌨️ Command line

```powershell
ambiluz                    # open (or raise) the app
ambiluz --toggle           # on/off
ambiluz --mode sync        # sync | flow | mono | music | race
ambiluz --brightness 60
ambiluz --color ff6a00     # solid color
ambiluz --probe            # detect the strip and print COM port / model / LEDs
ambiluz --status           # JSON status of the running app
```

## ❓ Troubleshooting

<details>
<summary>The strip is not found / "in use by another program"</summary>

- Run `ambiluz --probe`. You should see `COM4 … likely Skydimo (CH340)` (the number varies).
- **Close the official Skydimo app** (also from the tray) and remove it from startup. The same goes for OpenRGB,
  Prismatik, HyperHDR…
- No COM port at all? Install the CH340 driver (Windows Update usually does it, otherwise
  [CH341SER](https://www.wch-ic.com/downloads/CH341SER_EXE.html)).

</details>

<details>
<summary>Screen sync is black or frozen</summary>

- Pick the monitor with the LEDs: Screen sync → **Choose another screen…** cycles through your monitors.
- In games use borderless / windowed fullscreen. If it still fails, set `"capture_backend": "gdi"` in
  `%APPDATA%\Ambiluz\config.json`.
- Windows shows DRM-protected video (Netflix in a browser…) as black to every capture program.

</details>

<details>
<summary>Left and right are swapped / colors start in the wrong corner</summary>

Settings → Calibration → **Identify sides**: left must be red, top green, right blue. If not, change **Direction**;
use **Offset** if the strip starts in another corner.
</details>

<details>
<summary>Where are the settings and the log?</summary>

`%APPDATA%\Ambiluz\config.json` and `%APPDATA%\Ambiluz\ambiluz.log`.
</details>

## 🔬 How it works

Ambiluz talks to the controller over the COM port at 115200 baud using an Adalight-style frame
(`'A' 'd' 'a' 0x00 count_hi count_lo` + RGB × N) and asks the model with `Moni-A`. The screen is captured with DXGI
Desktop Duplication, downscaled to 160 px, averaged per LED with an integral image, smoothed and sent at ~30 fps.
See [CONTRIBUTING.md](CONTRIBUTING.md) for the code layout.

## ⚖️ License & disclaimer

[GPL-3.0-or-later](LICENSE). Ambiluz is an independent, unofficial project. It is **not affiliated with or endorsed by
Skydimo**; product names are used only to describe compatibility. Protocol details are based on public community
research ([SK0124 notes](https://github.com/amorwilliams/SK0124), [skydimo-rs](https://github.com/AirboZH/skydimo-rs),
and the [Skydimo OpenRGB fork](https://gitlab.com/skydimo-team/skydimo-open-rgb)).

<sub>Keywords: Skydimo Windows, Skydimo app alternative, Ambilight Windows, monitor backlight Windows, PC ambient light,
Adalight Windows, DXGI screen capture, SK0124, SK0127, SK0132, SK0134.</sub>
