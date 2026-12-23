# Changes in this fork

Fork of [SrNoelll/skydimo-windows](https://github.com/SrNoelll/skydimo-windows) (Ambiluz 1.0.0, Noel Alarcón),
GPL-3.0-or-later. Changes made in December 2026.

## 2.0.6+prism.4 (2026-12-23)

- Window changes: the hold on the previous color is shortened once consecutive distinct frames confirm the change (dark/color
  switches, a translucent backdrop over the whole perimeter, or a maximize/minimize animation on one half of the desktop).
  Single flashes, repeated frames and pure black or white screens do not trigger it. An instant change of only one half keeps the old timing.
- Simulated SKA134 at 30 fps, half-screen window over four animation frames: time to half of the color change went from 200 to 100 ms
  when maximizing and from 100 to 67 ms when minimizing (r3 to r4). These are packet timings, not measured light.
- Zones coming out of black no longer pull their neighbors back to a slower rise.
- *LED placement*: click an LED to keep it lit while it is selected (seven colors or any RGB). It replaces the 5-second hold button.
- The bundled profile is now neutral: automatic model and port, system language, no preset white balance or direction.
- Older reports, the original baseline archive and `START-UK.txt` are no longer in the tree; they remain under the tag `v2.0.5`.
- 1163 offline tests. Checked with a simulated strip only.

## 2.0.5+prism.1 (2026-12-23)

- 2.0.3: video calibration moved to a permanent button (also Alt+V and the tray), clearer wizard steps, new spin box arrows,
  tab icons, version number in the header.
- 2.0.4: zone color panel with the strip split by screen side; hovering shows the cable LED number and RGB. The screen
  thumbnail is now behind the *Screen* button. No additional capture.
- 2.0.5: LED placement editor. Each LED can be moved along the perimeter (front or rear view, hold to light one LED, even
  spacing per side, undo). Saved positions are used by *Edges* and *Anime* sampling and stored in `src/profile/config.json`.
- The bundled profile now starts in Ukrainian. Machine-specific calibration, process data and install lists were removed
  from the tree.
- Checked with a simulated strip only; the physical SKA134 strip was not part of the tests.

## 2.0.2+prism.1 — Ambiluz Prism (2026-12-21)

The fork was reorganised as **Ambiluz Prism**: the driver and connection are separated from the source, geometry,
color processing and time filters. The app is now a portable folder (`Start.cmd`, Python runtime in the release build)
and no longer installs itself or adds autostart. Source layout: `src/ambiluz` (app), `src/tests`, `bench/` (replay
benchmarks), `measurements/` (saved results), `baseline/` (the previous build used for paired comparisons).

- 2.0.0: setup wizard, four profiles, calibration import/export, live counters, per-side output diagnostics, "It blinked!"
  capture of the last five seconds and an offline trace viewer. In a paired replay of 19 scenarios, flashes went from 5 to 0
  and late-tick jumps from 131 to 0.
- 2.0.1: *Anime* sampling with an inner band per zone; *Color by video…* (phone recording → per-hue corrections, local FFmpeg).
- 2.0.2: *Auto → Sites…* chooses *Anime* or *Edges* from the domain of the active Opera window and local rules.
  Only a match flag and a fixed reason are kept; addresses and titles are not stored or logged.
- Not verified with this version: a live Opera session and the physical SKA134 strip.

## 1.0.0+hryu4 (candidate, 2026-12-21)

- On the 93-LED SKA134, Auto with smoothing now holds sudden near-black drops affecting at least four LEDs on one side of the desktop for up to 180 ms. A lasting change fades in over the next 85 ms. A genuinely dark panel can therefore take longer to show.
- A steep fall through neutral gray gets a 60 ms grace period to detect a two-step repaint. Uniform dark scenes pass through the existing filters.
- On the same desktop preset, broad patches of near-white appearing abruptly are held for up to 90 ms. This filters short reload flashes while keeping a colored window on the opposite side responsive.
- This extra hold is bypassed for fullscreen video, an entirely dark perimeter, power-off, sleep and lock. The previous sync filters still apply.
- The status command now reports per-edge brightness events in the outgoing LED data and counts protected dips. These figures describe the software output, not a measurement of the physical LEDs.
- Includes the fullscreen aspect detection and focus transition improvements from hryu3.

## 1.0.0+hryu3 (candidate, 2026-12-19)

- Fullscreen Auto detects pillarboxing and letterboxing, including aspect changes in the same player. With smoothing enabled it confirms three distinct captures, holds the preceding color while bars appear, then blends for about 133 ms. The label is an estimate from the detected picture area.
- On SKA134 with 93 LEDs and smoothing enabled, brief changes in each half are checked independently. A window focus change holds the previous output for 115 ms and blends to the new colors for another 105 ms.
- The status command reports the current crop and aggregate counters. No recording is required. Test coverage includes a simulated strip, repeated captures, playback controls, dark frames and abrupt format changes.
- Device discovery, startup preferences, installer and other hardware defaults remain as in hryu2. The test preset is a fixture only. This candidate has not been verified on a physical strip.

## 1.0.0+hryu2 (2026-12-11)

- **Exact zone sampling**: each LED averages its screen rectangle by covered area (pixels on a zone's edge count
  by the part inside it), on all four sides, in "Full screen" and "Video". Before, zones were rounded out to whole
  pixels and only the top row in "Video" was corrected.
- **Smoother switch to "Video"**: when the zone changes to the picture area (including "Auto" finding the bars),
  the LEDs over the side bars fade in over 0.9 s instead of jumping; a crop that settles mid-switch restarts the fade.
- The preview draws the "Video" crop on whole pixels; sampling keeps the exact 4% inset.

Modified files: `ambiluz/__init__.py`, `engine.py`, `tests/test_windows.py`.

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
