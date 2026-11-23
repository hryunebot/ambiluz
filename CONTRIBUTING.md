# Contributing

Thanks for helping! Ambiluz is small and easy to hack on. (The Linux version lives in
[skydimo-linux](https://github.com/SrNoelll/skydimo-linux) and shares the effects, layouts and GUI.)

## Run from source

```powershell
git clone https://github.com/SrNoelll/skydimo-windows.git; cd skydimo-windows
python -m venv .venv; .venv\Scripts\pip install -e . pytest
.venv\Scripts\python -m ambiluz
.venv\Scripts\python -m pytest -q tests
```

Set `AMBILUZ_CONFIG_DIR` to a scratch folder to test without touching your real settings (or the startup entry).
Close the installed Ambiluz first (`ambiluz --quit`): only one program can open the COM port.

## Project layout

| File | What it does |
|---|---|
| `ambiluz/device.py` | Serial protocol over pyserial (CH340, 115200 8N1, `Ada` header, `Moni-A` model query) |
| `ambiluz/models.py` | Known Skydimo models and LEDs per side |
| `ambiluz/layout.py` | LED geometry around the screen |
| `ambiluz/capture.py` | Screen capture: DXGI Desktop Duplication (dxcam) with a GDI StretchBlt fallback |
| `ambiluz/audio.py` | System audio capture (WASAPI loopback via soundcard) |
| `ambiluz/winsys.py` | Lock / sleep / display-off events, start with Windows, taskbar identity, UI language |
| `ambiluz/effects.py` | Flow, solid color, light-chase and music effects |
| `ambiluz/engine.py` | Frame loop: picks the mode, post-processes and sends frames |
| `ambiluz/gui.py` | Qt interface and tray icon |
| `ambiluz/locales/` | Translations |
| `install.ps1` | Per-user installer (venv, Start menu, `ambiluz` command, autostart) |

## Add a model

Add a line to `MODELS` in `ambiluz/models.py` with the string the strip answers to `Moni-A`
(shown by `ambiluz --probe`) and its LEDs per side.

## Add or improve a translation

Copy `ambiluz/locales/en.py` to `ambiluz/locales/<code>.py`, translate the values (keys are the
Spanish source strings) and add the code to `LANGUAGES` in `ambiluz/i18n.py`.

## Add an effect

Effects are plain functions in `ambiluz/effects.py` that return an `(n, 3)` array of RGB values
(0–255) in logical LED order. Register it in the matching `*_EFFECTS`/`*_STYLES` list.
