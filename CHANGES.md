# Changes in this fork

Fork of [SrNoelll/skydimo-windows](https://github.com/SrNoelll/skydimo-windows) (Ambiluz 1.0.0, Noel Alarcón),
GPL-3.0-or-later. Changes made in December 2026.

## 1.0.0+hryu1 (2026-12-07)

Tuned on an **SKA134** (93 LEDs). Other models keep the original behavior except where noted.

- **Screen zone "Auto"** (new choice next to "Full screen" and "Video"): full screen normally, the video
  area when a fullscreen window with black bars is in front. Also in the tray menu and as
  `ambiluz --sync-region auto|movie|full`. "Movie mode" is now called "Video"; it samples just inside the picture,
  past the bars and the player's timeline.
- **60 fps**: DXGI capture runs at 60 fps when the FPS setting is above 30 (slider now goes to 60).
- **SKA134 serial output**: frames are paced to the time they need on the 115200-baud wire; when only the start of
  the strip changed, only that part is sent (a full frame at least every 250 ms; disable with
  `"short_frames_enabled": false` in `config.json`).
- **Color balance in screen sync** (SKA134 measurements): less blue in yellows, oranges and reds, greens do not drift
  to cyan, violet and blue toned down, very dark colors fade to off.
- `ambiluz --config-dir PATH` uses another settings folder (kept in the "start with Windows" entry).
- `ambiluz --status` also reports the active zone and serial statistics.
- Installer and links point to this repository (`hryunebot/ambiluz`).

Modified files: `ambiluz/__init__.py`, `__main__.py`, `capture.py`, `config.py`, `device.py`, `engine.py`, `gui.py`,
`winsys.py`, `locales/en.py`, `locales/ru.py`, `tests/test_windows.py`, `install.ps1`, `README.md`,
`docs/README.es.md`, `CONTRIBUTING.md`, `pyproject.toml`.
