"""Motor: calcula los colores de cada fotograma y los envía a la tira."""

import math
import threading
import time
import traceback

from .i18n import _
import numpy as np

from . import models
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
        self.actual_fps = 0.0

        self.test = None                 # (tipo, t_inicio, duración)
        self.locked = False
        self.sleeping = False
        self._fade = 0.0
        self._prev_mode = None
        self._xfade_from = None
        self._xfade_t = 0.0
        self._xfade_to_movie = False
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
    def run_test(self, kind, duration=8.0):
        self.test = (kind, time.monotonic(), duration)

    def restart_capture(self, forget_screen=False):
        if forget_screen:
            self.capture.forget_screen()
        self._restart_capture = True

    def reconnect(self):
        self._close_device(_("Reconectando…"))
        self.next_connect = 0.0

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
        if self._force_reconnect:
            self._force_reconnect = False
            self._close_device(_("Reconectando…"))
            self.next_connect = 0.0
        if self.dev is not None:
            return True
        if now < self.next_connect:
            return False
        self.next_connect = now + 2.0
        port = self.cfg["port"]
        ports = list_ports()
        if port and port != "auto":
            cands = [port]
        else:
            cands = [p["path"] for p in ports if p["likely"]] or [p["path"] for p in ports]
        if not cands:
            self.device_msg = _("No se encuentra la tira (¿está conectada por USB?)")
            return False
        last_err = ""
        for path in cands:
            d = SerialDevice(path)
            try:
                d.open()
                model, serial = d.query()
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
        m = self.cfg["model"]
        if m == "auto":
            return self.detected_model or models.DEFAULT_MODEL
        return m

    def _ensure_layout(self):
        m = self.effective_model()
        key = (m, tuple(self.cfg["custom_segments"]), bool(self.cfg["reverse"]), int(self.cfg["offset"]))
        if key != self._layout_key or self.layout is None:
            if m == "custom":
                kind, segs = models.custom_kind(self.cfg["custom_segments"])
            else:
                kind, segs = models.lookup(m) or models.MODELS[models.DEFAULT_MODEL]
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
            fps = max(5, min(int(self.cfg["fps"]), limit))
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
        previous_crop = self.border_crop
        if test:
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
        if key != self._prev_mode or movie_crop_changed:
            if self._last_logical is not None and len(self._last_logical) == n:
                self._xfade_from = self._last_logical.copy()
                self._xfade_t = 0.0
                self._xfade_to_movie = movie and (movie_crop_changed or self._prev_mode == ("sync", False, False))
            self._prev_mode = key
        if self._xfade_from is not None:
            self._xfade_t += dt
            duration = 0.9 if self._xfade_to_movie else 0.5
            a = min(1.0, self._xfade_t / duration)
            if self._xfade_to_movie:
                a = a * a * (3.0 - 2.0 * a)
            colors = self._xfade_from * (1 - a) + colors * a
            if a >= 1.0:
                self._xfade_from = None
        self._last_logical = colors

        # --- encendido/apagado con fundido
        target = 1.0 if (want_on or test) else 0.0
        step = dt / 0.45
        self._fade += max(-step, min(step, target - self._fade))

        bright = 1.0 if test else cfg["brightness"] / 100.0
        gains = np.array([cfg["wb_r"], cfg["wb_g"], cfg["wb_b"]], np.float32) / 100.0
        balanced = sync_white_balance(colors, gains) if mode == "sync" and not test else colors * gains
        final = np.clip(balanced * (self._fade * bright), 0, 255)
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
            if sent:
                self._last_wire_context = context
            return sent
        except (DeviceError, OSError) as e:
            self._close_device(f"{_('Desconectado')} ({e}); {_('reintentando…')}")
            self.next_connect = now + 1.0

    # ------------------------------------------------------ sincronización
    def _sync(self, L, dt):
        cfg = self.cfg
        n = L.n
        frame = self.capture.poll()
        if frame is None:
            prev = self._sync_prev if self._sync_prev is not None else np.zeros((n, 3), np.float32)
            self._sync_prev = prev * math.exp(-dt * 0.5)
            return self._sync_prev
        self.preview_frame = frame
        H, W = frame.shape[:2]
        region = cfg["sync_region"]
        selection = (region, region == "auto" and self.capture.fullscreen)
        if selection != self._sync_selection:
            self.border = BorderDetector()
            self._sync_prev = None
            self._sync_selection = selection

        y0, y1, x0, x1 = 0, H, 0, W
        if region == "auto":
            region = "full"
            if selection[1]:
                bounds = self.border.update(frame)
                top, _, left, _ = bounds
                if top >= max(2, H * 0.04) or left >= max(2, W * 0.04):
                    y0, y1, x0, x1 = bounds
                    region = "movie"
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

        g = cfg["sync_gamma"] / 10.0
        if abs(g - 1.0) > 0.01:
            c = 255.0 * (np.clip(c, 0, 255) / 255.0) ** g
        sat = cfg["sync_saturation"] / 100.0
        if abs(sat - 1.0) > 0.01:
            gray = c.mean(axis=1, keepdims=True)
            c = np.clip(gray + (c - gray) * sat, 0, 255)
        lvl = cfg["sync_minlevel"] * 2.55
        c[c.max(axis=1) < lvl] = 0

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
