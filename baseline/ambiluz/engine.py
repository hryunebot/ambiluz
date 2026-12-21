"""Motor: calcula los colores de cada fotograma y los envía a la tira."""

import math
import threading
import time
import traceback

from .i18n import _
import numpy as np

from . import models
from .edge_monitor import EdgeMonitor
from .blink import BlinkBuffer
from . import calibration
from .desktop_dip import DesktopDipGuard
from .aspect import AutoBorders, aspect_label
from .audio import AudioCapture
from .capture import ScreenCapture
from .device import DeviceError, SerialDevice, SKA134_FRAME_LEDS, list_ports, max_fps
from .effects import Effects
from .layout import Layout

CHANNELS = {"RGB": [0, 1, 2], "RBG": [0, 2, 1], "GRB": [1, 0, 2],
            "GBR": [1, 2, 0], "BRG": [2, 0, 1], "BGR": [2, 1, 0]}


def sync_white_balance(colors, gains):
    """Compensate the wall-visible color shifts measured on the SKA134."""
    peak = colors.max(axis=1, keepdims=True)
    chroma = peak - colors.min(axis=1, keepdims=True)
    scale = np.maximum(peak, 1.0)
    saturation = chroma / scale
    neutral_weight = np.clip(1.0 - saturation / 0.25, 0.0, 1.0)
    balanced = colors * (1.0 + neutral_weight * (gains - 1.0))
    # Preserve the green in yellow while suppressing its residual blue.
    red, green, blue = colors.T
    level = scale[:, 0]
    yellow_margin = np.minimum(red, green) - blue
    yellow_weight = np.clip(yellow_margin / (0.20 * level), 0.0, 1.0)
    yellow_weight *= np.clip((red - 0.88 * green) / (0.12 * level), 0.0, 1.0)
    warmth = np.clip((red - green) / (0.15 * level), 0.0, 1.0)
    warmth *= np.clip((green - blue) / (0.12 * level), 0.0, 1.0)
    # Saturated reds may still contain more blue than green, unlike oranges.
    red_margin = red - np.maximum(green, blue)
    red_weight = np.clip((red_margin / level - 0.225) / 0.29, 0.0, 1.0)
    balanced[:, 1] *= 1.0 - np.maximum(0.45 * warmth, 0.30 * red_weight)
    balanced[:, 2] *= 1.0 - 0.75 * np.maximum(np.maximum(warmth, yellow_weight), red_weight)

    # Keep green-dominant pastels from drifting toward cyan.
    green_margin = green - np.maximum(red, blue)
    green_weight = np.clip(green_margin / (0.10 * level), 0.0, 1.0)
    balanced[:, 2] *= 1.0 - 0.62 * green_weight

    # The strip's blue output is disproportionately bright, particularly in violet.
    blue_weight = np.clip((blue - green) / (0.30 * level), 0.0, 1.0)
    balanced[:, 2] *= 1.0 - 0.30 * blue_weight
    cool_blue = blue_weight * np.clip((green - red + 0.08 * level) / (0.15 * level), 0.0, 1.0)
    balanced[:, 0] *= 1.0 - 0.30 * cool_blue
    balanced[:, 1] += 0.10 * balanced[:, 2] * cool_blue
    violet_margin = np.minimum(red, blue) - green
    violet_weight = np.clip(violet_margin / (0.25 * level), 0.0, 1.0)
    balanced[:, 2] *= 1.0 - 0.25 * violet_weight
    shadow_gain = np.clip(peak / 48.0, 0.0, 1.0)
    return balanced * shadow_gain * (1.0 - 0.35 * violet_weight[:, None])


def sample_rectangles(frame, rectangles):
    """Average each RGB rectangle, counting boundary pixels by their covered area."""
    height, width = frame.shape[:2]
    integral = np.zeros((height + 1, width + 1, 3), np.float64)
    interior = integral[1:, 1:]
    np.cumsum(frame, axis=0, dtype=np.float64, out=interior)
    np.cumsum(interior, axis=1, out=interior)

    def integral_at(x, y):
        # The integral of piecewise-constant pixels is bilinear within each pixel.
        ix, iy = x.astype(np.intp), y.astype(np.intp)
        nx, ny = np.minimum(ix + 1, width), np.minimum(iy + 1, height)
        dx, dy = (x - ix)[:, None], (y - iy)[:, None]
        upper = integral[iy, ix] * (1 - dx) + integral[iy, nx] * dx
        lower = integral[ny, ix] * (1 - dx) + integral[ny, nx] * dx
        return upper * (1 - dy) + lower * dy

    left, top, right, bottom = rectangles.T
    total = (integral_at(right, bottom) - integral_at(right, top)
             - integral_at(left, bottom) + integral_at(left, top))
    area = (right - left) * (bottom - top)
    return (total / area[:, None]).astype(np.float32)


class BorderDetector:
    """Detecta bandas negras (cine) de forma estable."""

    def __init__(self):
        self.current = None
        self.candidate = None
        self.count = 0

    def update(self, img):
        H, W = img.shape[:2]
        lum = img.max(axis=2)
        bright = lum > 28
        rows = np.flatnonzero(bright.mean(axis=1) > 0.03)
        # The fullscreen player timeline can span both black side bars.
        vertical_inset = H // 10
        cols = np.flatnonzero(bright[vertical_inset:H - vertical_inset].mean(axis=0) > 0.03)
        if self.current is None or self.current[1] > H or self.current[3] > W:
            self.current = (0, H, 0, W)
        if len(rows) == 0 or len(cols) == 0:
            return self.current                     # pantalla negra: no cambiar
        top, bottom = int(rows[0]), int(rows[-1]) + 1
        left, right = int(cols[0]), int(cols[-1]) + 1
        top = min(top, int(H * 0.4)) // 2 * 2
        left = min(left, int(W * 0.4)) // 2 * 2
        bottom = H - (min(H - bottom, int(H * 0.4)) // 2 * 2)
        right = W - (min(W - right, int(W * 0.4)) // 2 * 2)
        # simétrico: las bandas de cine son iguales arriba y abajo
        v = min(top, H - bottom)
        h = min(left, W - right)
        # An alert in a corner can make one black bar appear to vanish.
        # Only keep an established crop while the middle of both bars is dark.
        old_v, old_bottom, old_h, old_right = self.current
        if old_bottom + old_v == H and old_right + old_h == W:
            if h < old_h:
                mid = bright[H // 3:H - H // 3]
                if not (mid[:, :old_h].any() or mid[:, W-old_h:].any()):
                    h = old_h
            if v < old_v:
                mid = bright[:, W // 3:W - W // 3]
                if not (mid[:old_v].any() or mid[H-old_v:].any()):
                    v = old_v
        cand = (v, H - v, h, W - h)
        if cand == self.candidate:
            self.count += 1
        else:
            self.candidate, self.count = cand, 1
        if self.count >= 12 and cand != self.current:
            self.current = cand
        return self.current


class Engine(threading.Thread):
    def __init__(self, cfg):
        super().__init__(name="engine", daemon=True)
        self.cfg = cfg
        self.blink = BlinkBuffer()
        self._color_preview = None
        self._profile_source = self._trims = None
        self._profile_type = None
        self._ska_balance = False
        self._output = {k: cfg[k] for k in ("output_type", "generic_port", "generic_baud",
                                            "generic_segments", "wled_ip")}
        self._pending_output = None
        self.running = True
        self.capture = ScreenCapture(cfg)
        self.audio = AudioCapture()
        self.fx = Effects()
        self.border = BorderDetector()

        self.dev = None
        self.detected_model = None
        self.detected_serial = None
        self.device_msg = _("Buscando dispositivo…")
        self.next_connect = 0.0
        self._last_wire_context = None
        self._unlock_generation = 0

        self.layout = None
        self._layout_key = None
        self.preview_colors = np.zeros((0, 3), np.float32)
        self.preview_frame = None
        self.border_crop = None
        self.active_sync_region = "full"
        self._sync_selection = None
        self.auto_view = {}
        self._aspect_fade = False
        self.actual_fps = 0.0

        self.test = None                 # (tipo, t_inicio, duración)
        self.locked = False
        self.sleeping = False
        self._fade = 0.0
        self._prev_mode = None
        self._xfade_from = None
        self._xfade_t = 0.0
        self._xfade_to_movie = False
        self._auto_exit = False
        self._last_raw = None
        self.diag = dict(held=0, blank_input=0, blackout=0, gap=0,
                         last_blackout=None, last_gap=None, last_hold=None)
        self._last_tx = None
        self._was_lit = False
        self._pending_sample = None
        self._pending_time = 0.0
        self._wire_history = []
        self._edge_monitor = EdgeMonitor(self.diag)
        self._dip_guard = DesktopDipGuard(self.diag)
        self._before_history = []
        self._ramp = None
        self._grab_id = None
        self._focus_serial = 0
        self._focus_state = None
        self._focus_start = None
        self._raw_edges = []
        self._step = "init"
        self._previous_step = "init"
        self._tick_time = 0.0
        self.diag.update(aspect_changes=0, last_aspect=None, bar_holds=0)
        self.diag.update(switches=0, last_switch=None, focus_ticks=0, events=[])
        self.diag.update(before_pulse=0, before_upper_right=0, limited_ticks=0,
                         last_before=None, last_before_leds=0, last_before_delta=0,
                         last_before_output_delta=0)
        self.diag.update(reused_pending=0, last_reuse=None, pulse=0,
                         last_pulse=None, last_pulse_leds=0, upper_right_pulse=0,
                         last_upper_right=None, last_pulse_delta=0, max_gap_ms=0.0)
        self._last_logical = None
        self._sync_prev = None
        self._capture_last_need = 0.0
        self._audio_last_need = 0.0
        self._last_black = 0.0
        self._last_save = 0.0
        self._restart_capture = False
        self._force_reconnect = False
        self._watcher = None
        self.error = ""
        self._subscribe_power_events()

    # ------------------------------------------------------- eventos sistema
    def _subscribe_power_events(self):
        from .winsys import SessionWatcher

        def on_lock(locked):
            locked = bool(locked)
            if self.locked and not locked:
                self._unlock_generation += 1
            self.locked = locked

        def on_sleep(sleeping):
            self.sleeping = bool(sleeping)
            if not sleeping:                 # the COM port and the capture rarely survive sleep
                self._force_reconnect = True
                self._restart_capture = True

        try:
            self._watcher = SessionWatcher(on_lock, on_sleep)
        except Exception:  # noqa: BLE001
            self._watcher = None

    # ----------------------------------------------------------- API pública
    def save_blink(self):
        from pathlib import Path
        if self.locked or self.sleeping or not self.cfg["power"] or self.cfg["mode"] != "sync":
            raise ValueError("No active sync")
        return self.blink.save(Path(self.cfg.path).parent / "blinks")

    @staticmethod
    def _validate_output(settings):
        from .outputs import validate_output
        if settings["output_type"] == "skydimo":
            return
        validate_output(settings)
        seg = settings["generic_segments"]
        if (type(seg) is not list or len(seg) != 4 or not all(
                type(x) is int and 0 <= x <= 300 for x in seg) or not sum(seg)):
            raise ValueError("Choose the LED count for at least one side")

    def set_output(self, settings):
        # Only the engine thread owns devices. Edits remain a draft until
        # Apply, and no generic output ever falls back to probing Skydimo.
        new = {k: settings.get(k, self.cfg[k]) for k in self._output}
        self._validate_output(new)
        with self.cfg.lock:
            for k, v in new.items():
                self.cfg.set(k, v)
            self._pending_output = new

    def preview_color(self, rgb, draft):
        if self.dev is None or not self.cfg["power"] or self.locked or self.sleeping:
            self.end_color_preview()
            return False
        if len(rgb) != 3 or not all(type(v) is int and 0 <= v <= 255 for v in rgb):
            raise ValueError("RGB must contain three 8-bit channels")
        self.test = None
        self._color_preview = tuple(rgb), calibration.table(draft)
        return True

    def end_color_preview(self):
        self._color_preview = None

    def run_test(self, kind, duration=8.0):
        self.end_color_preview()
        self.test = (kind, time.monotonic(), duration)

    def restart_capture(self, forget_screen=False):
        if forget_screen:
            self.capture.forget_screen()
        self._restart_capture = True

    def reconnect(self):
        self._force_reconnect = True

    def shutdown(self):
        self.running = False
        self.join(timeout=2)
        try:
            if self.dev and self.layout:
                self.dev.send(bytes(3 * self.layout.n))
        except Exception:  # noqa: BLE001
            pass
        self._close_device(_("Cerrado"))
        if self._watcher is not None:
            self._watcher.close()
        self.capture.stop()
        self.audio.stop()
        self.cfg.save()

    # ---------------------------------------------------------- dispositivo
    def _close_device(self, msg):
        if self.dev:
            self.dev.close()
        self.dev = None
        self._last_wire_context = None
        self.device_msg = msg

    def _ensure_device(self, now):
        if self._pending_output is not None:
            self.end_color_preview()
            with self.cfg.lock:
                self._output, self._pending_output = self._pending_output, None
            self.detected_model = self.detected_serial = None
            self._force_reconnect = True
            self.blink.clear()
        if self._force_reconnect:
            self._force_reconnect = False
            self.detected_model = self.detected_serial = None
            self._close_device(_("Reconectando…"))
            self.next_connect = 0.0
        if self.dev is not None:
            return True
        if now < self.next_connect:
            return False
        self.next_connect = now + 2.0
        if self._output["output_type"] != "skydimo":
            from .outputs import open_output
            try:
                self._validate_output(self._output)
                d = open_output(self._output)
            except (ValueError, DeviceError, OSError) as exc:
                self.device_msg = str(exc)
                return False
            self.dev = d
            self.detected_model = d.model
            self.detected_serial = None
            self.device_msg = f"{d.model} · {d.path}"
            return True
        port = self.cfg["port"]
        ports = list_ports()
        cands = [p["path"] for p in ports if p["likely"] and p["path"] == "COM5"
                 and port in ("auto", "COM5")]
        if not cands:
            self.device_msg = _("No se encuentra la tira (¿está conectada por USB?)")
            return False
        last_err = ""
        for path in cands:
            d = SerialDevice(path)
            try:
                d.open()
                model, serial = d.query()
                if model != "SKA134":
                    d.close()
                    self.next_connect = float("inf")
                    self.device_msg = "COM5 • SKA134 не подтверждена"
                    return False
            except DeviceError as e:
                d.close()
                last_err = str(e)
                continue
            except OSError as e:
                d.close()
                last_err = str(e)
                continue
            self.dev = d
            if model:
                self.detected_model, self.detected_serial = model, serial
            if model and not models.lookup(model) and self.cfg["model"] == "auto":
                self.device_msg = (f"{_('Modelo no reconocido')}: {model} · {path} — "
                                   f"{_('se usa')} {models.DEFAULT_MODEL}; "
                                   f"{_('abre un issue en GitHub para añadirlo')}")
                return True
            self.device_msg = f"{_('Conectado')}: {model or _('modelo desconocido')} · {path}"
            return True
        self.device_msg = last_err or _("No se pudo abrir el puerto")
        return False

    # --------------------------------------------------------------- layout
    def effective_model(self):
        if self._output["output_type"] != "skydimo":
            return "custom"
        m = self.cfg["model"]
        if m == "auto":
            return self.detected_model or models.DEFAULT_MODEL
        return m

    def _ensure_layout(self):
        m = self.effective_model()
        generic = self._output["output_type"] != "skydimo"
        segments = self._output["generic_segments"] if generic else self.cfg["custom_segments"]
        if generic and (not isinstance(segments, list) or len(segments) != 4 or
                        not all(type(x) is int and 0 <= x <= 300 for x in segments)):
            segments = [0, 0, 0, 0]   # invalid settings leave the device disconnected
        key = (m, tuple(segments), bool(self.cfg["reverse"]), int(self.cfg["offset"]),
               self._output["output_type"])
        if key != self._layout_key or self.layout is None:
            if m == "custom":
                kind, segs = models.custom_kind(segments)
            else:
                kind, segs = models.lookup(m) or models.MODELS[models.DEFAULT_MODEL]
            self._reset_sync_history()
            self.layout = Layout(kind, segs, self.cfg["reverse"], self.cfg["offset"])
            self._layout_key = key
            self._sync_prev = None
            self._last_logical = None
            self._xfade_from = None
        return self.layout

    # ----------------------------------------------------------- bucle
    def run(self):
        last = time.perf_counter()
        fps_n, fps_t = 0, last
        while self.running:
            device = self.dev
            if device is not None:
                device.wait_until_ready()
            t0 = time.perf_counter()
            dt = min(0.2, max(0.001, t0 - last))
            last = t0
            sent_leds = 0
            try:
                sent_leds = self._frame(time.monotonic(), dt)
                self.error = ""
            except Exception as e:  # noqa: BLE001
                self.error = f"{type(e).__name__}: {e}"
                traceback.print_exc()
                time.sleep(0.2)
            fps_n += bool(sent_leds)
            if t0 - fps_t >= 1.0:
                self.actual_fps = fps_n / (t0 - fps_t)
                fps_n, fps_t = 0, t0
            if t0 - self._last_save > 1.5:
                self._last_save = t0
                try:
                    self.cfg.save()
                except OSError:
                    pass
            n = self.layout.n if self.layout else 65
            limit = 60 if self.dev and self.dev.model == "SKA134" and n == SKA134_FRAME_LEDS else max_fps(n)
            if self.dev is not None and self._output["output_type"] != "skydimo":
                from .outputs import output_limit
                limit = output_limit(self._output, n)
            fps = min(limit, max(5, int(self.cfg["fps"])))
            rest = 1.0 / fps - (time.perf_counter() - t0)
            if rest > 0:
                time.sleep(rest)

    def _frame(self, now, dt):
        cfg = self.cfg
        self._ensure_device(now)
        L = self._ensure_layout()
        n = L.n
        mode = cfg["mode"]

        test = self.test
        if test and now - test[1] > test[2]:
            self.test = test = None

        suspended = cfg["off_on_lock"] and (self.locked or self.sleeping)
        want_on = bool(cfg["power"]) and not suspended

        if self.locked or self.sleeping or not want_on or self.dev is None:
            self.end_color_preview()
        preview = self._color_preview
        if preview is not None:
            test = ("calibration", now, 1)
            mode = "sync"

        # --- recursos: captura de pantalla y audio
        need_capture = want_on and mode == "sync" and not test
        if self._restart_capture:
            self._restart_capture = False
            self.capture.stop()
        if need_capture:
            self._capture_last_need = now
            if self.capture.state == "idle":
                self.capture.start()
        elif self.capture.state != "idle" and now - self._capture_last_need > 3.0:
            self.capture.stop()
            self.preview_frame = None

        need_audio = want_on and mode == "music" and not test
        if need_audio:
            self._audio_last_need = now
            dev = cfg["music_device"]
            if self.audio.state == "idle" or (self.audio.state == "running" and self.audio.device != dev) \
                    or (self.audio.state == "error" and now > self.audio.retry_at):
                self.audio.start(dev)
            self.audio.poll()
        elif self.audio.state != "idle" and now - self._audio_last_need > 3.0:
            self.audio.stop()

        # --- colores lógicos
        if not need_capture or self.dev is None or self._last_wire_context is None:
            self._reset_sync_history()
        self._tick_time = now
        self._blink_zones = None
        self._blink_mode = "missing"
        self._blink_full = False
        self._blink_fade = self._fade
        if not need_capture or self.locked or self.sleeping:
            self.blink.clear()
        previous_crop = self.border_crop
        if preview is not None:
            colors = np.broadcast_to(np.asarray(preview[0], np.float32), (n, 3)).copy()
        elif test:
            colors = self._test_pattern(L, now - test[1], test[0])
        elif mode == "sync":
            colors = self._sync(L, dt)
        elif mode == "flow":
            colors = self.fx.flow(L, cfg, dt)
        elif mode == "mono":
            colors = self.fx.mono(L, cfg, dt)
        elif mode == "music":
            colors = self.fx.music(L, cfg, dt, self.audio.window(), now)
        elif mode == "race":
            colors = self.fx.race(L, cfg, dt)
        else:
            colors = np.zeros((n, 3), np.float32)
        colors = np.asarray(colors, np.float32).reshape(n, 3)

        # Movie sampling can light LEDs that were dark over the side bars.
        movie = mode == "sync" and not test and self.active_sync_region == "movie"
        key = (mode, bool(test), movie)
        # The detected crop can settle partway through a manual switch.
        movie_crop_changed = (movie and self._xfade_to_movie and self._xfade_from is not None
                              and self.border_crop != previous_crop)
        # A fullscreen player may change aspect without changing mode or focus.
        aspect_changed = (mode == "sync" and not test and cfg["sync_region"] == "auto"
                          and cfg["sync_smooth_enabled"] and self.auto_view.get("fullscreen")
                          and previous_crop is not None and self.border_crop != previous_crop)
        if key != self._prev_mode or movie_crop_changed or aspect_changed:
            self._aspect_fade = bool(aspect_changed)
            if self._last_logical is not None and len(self._last_logical) == n:
                self._xfade_from = self._last_logical.copy()
                self._xfade_t = 0.0
                self._xfade_to_movie = movie and (movie_crop_changed or self._prev_mode == ("sync", False, False))
            self._auto_exit = (self._prev_mode == ("sync", False, True)
                               and key == ("sync", False, False)
                               and cfg["sync_region"] == "auto")
            self._prev_mode = key
        if self._xfade_from is not None:
            self._xfade_t += dt
            duration = 0.9 if self._xfade_to_movie else (0.066 if self._auto_exit else 0.5)
            if self._aspect_fade:
                duration = 0.133
            a = min(1.0, self._xfade_t / duration)
            if self._xfade_to_movie or self._aspect_fade:
                a = a * a * (3.0 - 2.0 * a)
            colors = self._xfade_from * (1 - a) + colors * a
            if a >= 1.0:
                self._xfade_from = None
        self._last_logical = colors

        # --- encendido/apagado con fundido
        target = 1.0 if (want_on or test) else 0.0
        step = dt / 0.45
        self._fade += max(-step, min(step, target - self._fade))

        bright = 1.0 if test and preview is None else cfg["brightness"] / 100.0
        gains = np.array([cfg["wb_r"], cfg["wb_g"], cfg["wb_b"]], np.float32) / 100.0
        # Preserve the original SKA134 tuning on that strip. Other outputs
        # start with the regular channel gains, not a wall-specific preset.
        self._ska_balance = self.effective_model() == "SKA134" and mode == "sync"
        if self._profile_source is not cfg["color_profiles"] or self._profile_type != cfg["output_type"]:
            self._profile_source = cfg["color_profiles"]
            self._profile_type = cfg["output_type"]
            self._trims = calibration.table(calibration.current_profile(cfg))
        if not test or preview is not None:
            balanced = sync_white_balance(colors, gains) if self._ska_balance else colors * gains
            balanced = calibration.correct(colors, balanced, preview[1] if preview is not None else self._trims)
        else:
            balanced = colors * gains
        final = np.clip(balanced * (self._fade * bright), 0, 255)
        before = final
        enabled = (need_capture and self._protection_enabled(dt)
                   and self._fade == 1.0 and self._grab_id is not None)
        self._step = "crossfade" if self._xfade_from is not None else "bypass"
        if enabled and self._xfade_from is None:
            group = (self._layout_key, self._unlock_generation, cfg["monitor"],
                     cfg["sync_region"], self.active_sync_region, bright, tuple(gains))
            final = self._smooth_local(final, now, group)
        else:
            self._ramp = None
        if enabled:
            focus_key = (self._layout_key, self._unlock_generation, cfg["monitor"],
                         cfg["sync_region"], bright, tuple(gains))
            final = self._on_switch(final, now, focus_key)
        else:
            self._focus_state = None
            self._focus_start = None
        self.preview_colors = final

        if self.dev is None:
            return
        if self._fade <= 0.0 and target == 0.0:
            if now - self._last_black < 0.5:
                return
            self._last_black = now
        color_order = cfg["color_order"]
        context = (key, self._layout_key, color_order, cfg["sync_region"],
                   self.active_sync_region, self._unlock_generation, want_on)
        phys = final[L.perm][:, CHANNELS.get(color_order, CHANNELS["RGB"])]
        data = np.rint(phys).astype(np.uint8).tobytes()
        try:
            allow_short = (cfg["short_frames_enabled"] and mode == "sync" and not test
                           and want_on and context == self._last_wire_context)
            sent = self.dev.send_frame(data, now, allow_short=allow_short)
            if need_capture and not self.locked and not self.sleeping:
                self.blink.add(self, dt, sent, data)
            if sent:
                self._last_wire_context = context
                if need_capture:
                    stamp = time.monotonic()
                    lit = bool(phys.max() > 2.5)
                    if self._was_lit and not lit:
                        self.diag["blackout"] += 1
                        self.diag["last_blackout"] = time.strftime("%H:%M:%S")
                    if self._last_tx is not None and stamp - self._last_tx > max(0.12, 3 / max(5, cfg["fps"])):
                        self.diag["gap"] += 1
                        self.diag["last_gap"] = time.strftime("%H:%M:%S")
                    if self._last_tx is not None:
                        self.diag["max_gap_ms"] = max(self.diag["max_gap_ms"], round(1000 * (stamp - self._last_tx), 1))
                    self._last_tx, self._was_lit = stamp, lit
                    # A prefix update keeps the unchanged tail of the previous
                    # packet. Observe what the controller actually received.
                    wire = data if sent == n else getattr(self.dev, "_last_sent_frame", None)
                    if wire is not None and len(wire) == 3 * n:
                        prior = wire
                        if before is not final:
                            rgb = before[L.perm][:, CHANNELS.get(color_order, CHANNELS["RGB"])]
                            prior = np.rint(rgb).astype(np.uint8).tobytes()
                        self._watch_wire(prior, stamp, before=True, actual=wire)
                        self._watch_wire(wire, stamp)
                        self._edge_monitor.watch(wire, stamp, L, self._grab_id,
                                                 self.active_sync_region, self._step, self._raw_edges,
                                                 self.auto_view.get("fullscreen"))
                        self._previous_step = self._step
                    else:
                        self._edge_monitor.reset()
                        self._wire_history.clear()
                        self._before_history.clear()
            return sent
        except (DeviceError, OSError) as e:
            self._close_device(f"{_('Desconectado')} ({e}); {_('reintentando…')}")
            self.next_connect = now + 1.0

    # ------------------------------------------------------ sincronización
    def _reset_sync_history(self):
        # A new layout can have the same number of LEDs but a different
        # physical ordering. Never compare frames across these boundaries.
        self._pending_sample = self._last_raw = self._ramp = None
        self._focus_state = self._focus_start = None
        self._wire_history.clear()
        self._before_history.clear()
        self._raw_edges.clear()
        self._dip_guard.reset()
        self._edge_monitor.reset()
        self._was_lit = False
        self._last_tx = None

    def _protection_enabled(self, dt):
        # This controls only transient rejection. The ordinary smoother and
        # automatic aspect detection continue to use their own settings.
        return (self.cfg["sync_smooth_enabled"] and self.cfg["sync_protection"]
                and self.dev is not None and self.cfg["power"] and self.test is None
                and not self.locked and not self.sleeping and dt <= .080)

    def _on_switch(self, target, now, key):
        state = self._focus_state
        if state is None or state[0] != key:
            self._focus_start = None
            self._focus_state = (key, self._focus_serial, target, target)
            return target
        _, serial, previous, anchor = state
        if serial != self._focus_serial:
            self._focus_start = now
            anchor = previous
            self.diag["switches"] += 1
            self.diag["last_switch"] = time.strftime("%H:%M:%S")
        age = now - self._focus_start if self._focus_start is not None else 1.0
        if age < 0.220:
            # Keep sending full packets even while Windows changes focus.
            self.diag["focus_ticks"] += 1
            weight = max(0.0, (age - 0.115) / 0.105)
            weight = weight**2 * (3.0 - 2.0 * weight)
            self._step = "hold" if weight == 0 else "blend"
            output = anchor + (target - anchor) * weight
        else:
            output = target
            anchor = target
        self._focus_state = (key, self._focus_serial, output, anchor)
        return output

    def _smooth_local(self, target, now, group):
        """Ramp short changes after white balance, keeping normal cuts responsive."""
        self._step = "steady"
        state = self._ramp
        self._ramp = (group, target, np.full(len(target), -1.0), self._grab_id, target)
        if state is None or group != state[0]:
            return target
        _, anchor, started, last_grab, previous = state
        delta = np.abs(target - anchor).max(axis=1)
        # Count each side independently. Pass uniform cuts, but do not bypass
        # protection of the opposite corner when a half-screen window repaints.
        coverage = self.layout.changed_fraction(delta >= 18)
        wide = coverage > .85
        if np.count_nonzero(delta >= 18) > len(target)*0.75 and np.ptp(target, axis=0).max() < 6:
            self._step = "uniform"
            return target
        if target.max() <= 3:
            self._step = "black"
            return target
        active = started >= 0
        fresh = (delta >= 18) & ~active
        if wide.any():
            self._step = "wide"
            diff = target - anchor
            for half in self.layout.halves:
                if wide[half].any():
                    med = np.median(diff[half], axis=0)
                    typical = np.abs(diff[half] - med).max(axis=1) < 9
                    skip = wide[half] & typical
                    fresh[half] &= ~skip
                    active[half] &= ~skip
        releasing = self._dip_guard.releasing
        if releasing is not None:
            active &= ~releasing
            fresh &= ~releasing
        started[fresh] = now
        age = now - started
        keep = ((active & (delta > 9)) | fresh) & (age < 0.14)
        if not keep.any():
            return target
        # One common fraction per LED keeps the hue of the transition intact.
        # A large, persistent highlight should remain quickly visible.
        fraction = np.interp(age[keep], [0, 1/30, 2/30, 3/30, 4/30],
                             [0.07, 0.16, 0.28, 0.62, 1.0])
        fast = np.clip((delta[keep] - 62.0) / 100.0, 0.0, 0.58)
        # Preserve responsiveness for a very small cursor/highlight. A wider
        # flash is more visible and needs the full ramp.
        fast = np.maximum(fast, 0.40 * np.clip((.275 - coverage[keep]) / .15, 0.0, 1.0))
        fraction += (1.0 - fraction) * fast
        result = target.copy()
        result[keep] = anchor[keep] + (target[keep] - anchor[keep]) * fraction[:, None]
        if self._grab_id == last_grab:
            result = previous.copy()
        next_anchor = target.copy()
        next_anchor[keep] = anchor[keep]
        started[~keep] = -1.0
        self._ramp = (group, next_anchor, started, self._grab_id, result)
        self._step = "local" if not wide.any() else "mixed"
        self.diag["limited_ticks"] += 1
        return result

    def _watch_wire(self, data, stamp, before=False, actual=None):
        """Flag a short excursion and return in RGB sent to the serial driver.
        Nothing about the screen, window names or RGB values is written to disk.
        """
        samples = self._before_history if before else self._wire_history
        current = np.frombuffer(data, np.uint8).reshape(self.layout.n, 3).astype(np.int16)
        if len(samples) >= 2:
            previous = samples[-1][1]
            events = np.zeros(self.layout.n, dtype=bool)
            delta = 0
            remaining = 0
            if before:
                sent = np.frombuffer(actual, np.uint8).reshape(self.layout.n, 3).astype(np.int16)
            # Detect a return within 1-3 transmitted frames. The end points
            # must agree, so a sustained change of window alone won't count.
            for index, (old_time, old) in enumerate(samples[:-1]):
                if stamp - old_time > 0.170:
                    continue
                same = np.abs(current - old).max(axis=1) <= 10
                excess = np.maximum(previous - np.maximum(old, current),
                                    np.minimum(old, current) - previous).max(axis=1)
                flagged = same & (excess >= 30)
                if before and flagged.any() and len(self._wire_history) == len(samples):
                    first = self._wire_history[index][1]
                    last = self._wire_history[-1][1]
                    residual = np.maximum(last - np.maximum(first, sent),
                                          np.minimum(first, sent) - last).max(axis=1)
                    remaining = max(remaining, int(residual[flagged].max()))
                events |= flagged
                delta = max(delta, int(np.where(same, excess, 0).max()))
            if events.any():
                ids = np.flatnonzero(events)
                order = self.layout.perm
                corner = self.layout.upper_right[order]
                item = dict(time=time.strftime("%H:%M:%S"), stage="before" if before else "sent",
                            leds=int(ids.size), lo=int(ids[0]), hi=int(ids[-1]),
                            corner=bool(events[corner].any()), delta=delta, step=self._step, peak_step=self._previous_step,
                            area=self.active_sync_region)
                if self._focus_start is not None:
                    item["since_switch_ms"] = int((self._tick_time - self._focus_start) * 1000)
                    if not 0 <= item["since_switch_ms"] < 2000:
                        item.pop("since_switch_ms")
                if self._raw_edges:
                    spans = np.ptp(np.stack([x for t,x in self._raw_edges]), axis=0).max(axis=1)
                    left, right = self.layout.halves
                    item.update(raw_left=int(round(spans[left[order]].max(initial=0))),
                                raw_right=int(round(spans[right[order]].max(initial=0))),
                                raw_corner=int(round(spans[corner].max(initial=0))),
                                raw_same_leds=int(round(spans[ids].max())))
                if before:
                    item["remaining"] = remaining
                self.diag["events"] = (self.diag["events"] + [item])[-8:]
            if events.any() and before:
                self.diag["before_pulse"] += 1
                self.diag["before_upper_right"] += int(events[corner].any())
                self.diag["last_before"] = time.strftime("%H:%M:%S")
                self.diag["last_before_leds"] = int(events.sum())
                self.diag["last_before_delta"] = delta
                self.diag["last_before_output_delta"] = remaining
            elif events.any():
                when = time.strftime("%H:%M:%S")
                self.diag["pulse"] += 1
                self.diag["last_pulse"] = when
                self.diag["last_pulse_leds"] = int(events.sum())
                self.diag["last_pulse_delta"] = delta
                if events[corner].any():
                    self.diag["upper_right_pulse"] += 1
                    self.diag["last_upper_right"] = when
        samples.append((stamp, current))
        del samples[:-4]

    def _sync(self, L, dt):
        cfg = self.cfg
        n = L.n
        frame, sequence, fullscreen, self._focus_serial = self.capture.sync_snapshot()
        self._grab_id = sequence if frame is not None else None
        self._blink_full = fullscreen
        if frame is None:
            self._dip_guard.reset()
            self._pending_sample = None
            self._last_raw = None
            prev = self._sync_prev if self._sync_prev is not None else np.zeros((n, 3), np.float32)
            self._sync_prev = prev * math.exp(-dt * 0.5)
            return self._sync_prev
        self.preview_frame = frame
        H, W = frame.shape[:2]
        region = cfg["sync_region"]
        selection = (region, region == "auto" and fullscreen)
        token = (sequence, selection, self._layout_key)
        if self._pending_sample == token and self._sync_prev is not None:
            self._pending_time += dt
            if (self._pending_time < 0.080 and self._protection_enabled(dt)
                    and not self._dip_guard.deadline_due(self._tick_time)
                    and len(self._sync_prev) == n):
                # Keep sending full packets. A duplicate capture is not an
                # independent confirmation. Bound the wait for static DXGI.
                self._blink_mode = "repeat"
                self.diag["reused_pending"] += 1
                self.diag["last_reuse"] = time.strftime("%H:%M:%S")
                return self._sync_prev
        self._pending_sample = None
        if selection != self._sync_selection:
            self._dip_guard.reset()
            self.border = AutoBorders() if selection[1] else BorderDetector()
            self.auto_view = {}
            if self._sync_selection is None or self._sync_selection[0] != region:
                self._sync_prev = None
                self._last_raw = None
            self._sync_selection = selection

        y0, y1, x0, x1 = 0, H, 0, W
        if region == "auto":
            region = "full"
            if selection[1]:
                old_bounds = self.border.current or (0,H,0,W)
                bounds = self.border.update(frame, sequence, dt, cfg["sync_smooth_enabled"])
                self.auto_view = dict(fullscreen=True,
                                      aspect=aspect_label(bounds, (H,W), self.capture.screen_size),
                                      bounds=bounds, grid=(W,H), pending=self.border.count)
                if bounds != old_bounds:
                    self.diag["aspect_changes"] += 1
                    self.diag["last_aspect"] = time.strftime("%H:%M:%S")
                    self._ramp = None
                    self._last_raw = None
                if (self.border.hold and self._sync_prev is not None and len(self._sync_prev)==n
                        and not self.locked and not self.sleeping and cfg["power"]):
                    self._blink_mode = "bars"
                    self.diag["bar_holds"] += 1
                    return self._sync_prev
                if bounds != (0,H,0,W):
                    y0, y1, x0, x1 = bounds
                    region = "movie"
            else:
                self.auto_view = dict(fullscreen=False, bounds=(0,H,0,W), grid=(W,H))
        elif cfg["sync_blackborder"] or region == "movie":
            y0, y1, x0, x1 = self.border.update(frame)
        self.active_sync_region = region
        self.border_crop = (y0, y1, x0, x1, H, W)
        if region == "movie":
            # Sample just inside the video frame, past the bars and player chrome.
            inset_y = (y1 - y0) * 0.04
            inset_x = (x1 - x0) * 0.04
            # The preview draws on an integer grid. Keep the exact inset for sampling.
            self.border_crop = (y0 + round(inset_y), y1 - round(inset_y),
                                x0 + round(inset_x), x1 - round(inset_x), H, W)
            y0, y1 = y0 + inset_y, y1 - inset_y
            x0, x1 = x0 + inset_x, x1 - inset_x
        ch, cw = y1 - y0, x1 - x0
        if region == "top":
            y1 = y0 + max(1, ch // 2)
        elif region == "bottom":
            y0 = y1 - max(1, ch // 2)
        elif region == "left":
            x1 = x0 + max(1, cw // 2)
        elif region == "right":
            x0 = x1 - max(1, cw // 2)
        ch, cw = y1 - y0, x1 - x0

        depth = cfg["sync_depth"] / 100.0
        rectangles = L.rects(depth) * (cw, ch, cw, ch) + (x0, y0, x0, y0)
        c = sample_rectangles(frame, rectangles)
        if cfg["power"] and self.dev is not None and not self.locked and not self.sleeping:
            # Keep only recent edge averages in memory, before calibration.
            stamp = time.monotonic()
            self._raw_edges.append((stamp, c[L.perm].copy()))
            self._raw_edges = [x for x in self._raw_edges[-9:] if stamp-x[0] < 0.26]

        g = cfg["sync_gamma"] / 10.0
        if abs(g - 1.0) > 0.01:
            c = 255.0 * (np.clip(c, 0, 255) / 255.0) ** g
        sat = cfg["sync_saturation"] / 100.0
        if abs(sat - 1.0) > 0.01:
            gray = c.mean(axis=1, keepdims=True)
            c = np.clip(gray + (c - gray) * sat, 0, 255)
        lvl = cfg["sync_minlevel"] * 2.55
        c[c.max(axis=1) < lvl] = 0

        if self.dev is not None and not self.locked and not self.sleeping and n <= 1200:
            self._blink_zones = np.asarray(c, dtype="<f4").tobytes()
            self._blink_mode = "sample"
        return self._filter_zones(L, dt, c, fullscreen, region, token, H, W)

    def _filter_zones(self, L, dt, c, fullscreen, region, token, H, W):
        """Shared path for captured and offline LED samples."""
        cfg = self.cfg
        n = L.n
        # A tab repaint can black out an entire panel while the window
        # handle stays the same. Check it before delayed/local smoothing.
        protected = self._protection_enabled(dt)
        if (protected and cfg["sync_region"] == "auto" and not fullscreen
                and region == "full" and self._fade >= 1.0 and self._xfade_from is None):
            context = (self._layout_key, self._unlock_generation, cfg["monitor"], H, W)
            c = self._dip_guard.apply(c, self._tick_time, context, L.side)
        else:
            self._dip_guard.reset()

        # Confirm abrupt local changes on a fresh capture. A normal scene cut
        # changes many zones and goes through immediately. No frame history on disk.
        raw = c
        previous = self._last_raw
        blank = float(c.max()) <= 5.0
        if blank:
            self.diag["blank_input"] += 1
        if (protected and previous is not None and previous.shape == c.shape
                and self._sync_prev is not None and self._sync_prev.shape == c.shape):
            transition = (np.abs(raw - previous).max(axis=1) > 18)
            # A page reload may leave the browser sidebar or title bar dark.
            white_flash = (raw.mean() > previous.mean() + 60 and previous.mean() < 150
                           and self._sync_prev.mean() < 150
                           and np.count_nonzero(raw.min(axis=1) >= 220) >= max(1, n // 2))
            white = self._dip_guard.white_hold
            # Keep the legacy first-frame check for a whole page. On split
            # desktops the other window must still be free to change color.
            if white is not None and np.count_nonzero(white) < n * .65:
                white_flash = False
            if white_flash or (blank and previous.max() > 18 and self._sync_prev.max() > 18):
                c = self._sync_prev.copy()
            elif transition.any():
                # Do not let activity in one half disable confirmation in the other.
                transition &= L.changed_fraction(transition) <= .40
                stable = (np.abs(previous - self._sync_prev).max(axis=1) < 10)
                # Include partial boundary pixels from the same UI element.
                hold = L.neighbors(transition) & stable
                if self._dip_guard.releasing is not None:
                    hold &= ~self._dip_guard.releasing
                if hold.any():
                    c = raw.copy()
                    c[hold] = self._sync_prev[hold]
            if white is not None:
                if c is raw:
                    c = raw.copy()
                c[white] = self._sync_prev[white]
            if c is not raw:
                self._pending_sample = token
                self._pending_time = 0.0
                self.diag["held"] += 1
                self.diag["last_hold"] = time.strftime("%H:%M:%S")
        self._last_raw = raw if protected else None
        if cfg["sync_smooth_enabled"] and self._sync_prev is not None and len(self._sync_prev) == n:
            s = cfg["sync_smooth"] / 100.0
            if region == "movie":
                s = min(0.97, s + 0.15)
            keep = (s * 0.94) ** (dt * 30.0)
            c = self._sync_prev * keep + c * (1 - keep)
        self._sync_prev = c
        return c

    # ------------------------------------------------------------ pruebas
    def _test_pattern(self, L, t, kind):
        n = L.n
        out = np.zeros((n, 3), np.float32)
        if kind == "sides":
            cols = {0: (255, 0, 0), 1: (0, 255, 0), 2: (0, 0, 255), 3: (255, 255, 255)}
            for code, col in cols.items():
                out[L.side == code] = col
            if int(t * 3) % 2 == 0:                  # primer LED físico parpadea en blanco
                out[L.perm[0]] = (255, 255, 255)
            return out
        if kind == "sweep":
            k = int(t * 12) % n                         # recorre en orden físico
            out[L.perm[k]] = (255, 255, 255)
            if k > 0:
                out[L.perm[k - 1]] = (80, 80, 80)
            return out
        if kind == "rgb":
            seq = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)]
            out[:] = seq[int(t / 1.5) % 4]
            return out
        return out
