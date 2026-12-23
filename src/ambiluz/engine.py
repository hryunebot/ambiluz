"""Motor: calcula los colores de cada fotograma y los envía a la tira."""

import math
import threading
import time
import traceback

from .i18n import _
import numpy as np

from . import models, profiles, placement
from .edge_monitor import EdgeMonitor
from .blink import BlinkBuffer
from . import calibration
from .desktop_dip import DesktopDipGuard
from .aspect import AutoBorders, aspect_label
from .audio import AudioCapture
from .capture import ScreenCapture
from .device import DeviceError
from .layout import SIDES
from .sampling import sample_rectangles, BorderDetector
from .color_pipeline import sync_white_balance, adjust_samples, render_colors
from .signal_filters import SignalFilters
from .metrics import LiveMetrics
from .transport import TransportMixin
from .effects import Effects
from .layout import Layout

CHANNELS = {"RGB": [0, 1, 2], "RBG": [0, 2, 1], "GRB": [1, 0, 2],
            "GBR": [1, 2, 0], "BRG": [2, 0, 1], "BGR": [2, 1, 0]}


class Engine(TransportMixin, SignalFilters, threading.Thread):
    def __init__(self, cfg, demo=False):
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
        self._layout_key = self._base_layout_key = self._placement_source = None
        self.preview_colors = np.zeros((0, 3), np.float32)
        self.preview_frame = None
        self.border_crop = None
        self.active_sync_region = "full"
        self._sync_selection = None
        self._sampling_key = None
        self.sampling_reason = "manual"
        self.active_sampling = "edges"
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
        self._pending_until = 0.0
        self._pending_local = None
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
        self.demo = demo
        self.paused = False
        self._zone_preview = None
        self.metrics = LiveMetrics()
        self._captured_at = 0.
        self._black_since = self._ui_reference = self._panel = None
        self._late_streak = 0
        self._desktop = False
        self.diag.update(overlay_ticks=0, desktop_blank_holds=0, late_checks=0,
                         late_pairs=0, pending_expired=0, panel_holds=0)
        self._init_transport()
        if not self.demo:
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

    def set_paused(self, paused):
        self.paused = bool(paused)
        if self.paused:
            self.end_zone_preview()
            self.end_color_preview()
            self.test = None
        self._restart_capture = True

    def preview_zone(self, kind, segments, reverse, offset, color_order, indices, rgb=(255,255,255)):
        # Publish the replacement in one assignment. A transient None would
        # let the render thread send a full desktop frame between two clicks.
        if (self.dev is None or self.layout is None or not self.cfg["power"]
                or self.locked or self.sleeping or self.paused):
            self.end_zone_preview()
            return False
        if (kind not in SIDES or len(segments) != len(SIDES[kind])
                or not all(type(v) is int and 0 <= v <= 1200 for v in segments)
                or not 1 <= sum(segments) <= 1200 or sum(segments) != self.layout.n
                or color_order not in CHANNELS or len(rgb) != 3 or
                not all(type(v) is int and 0 <= v <= 255 for v in rgb)):
            self.end_zone_preview()
            return False
        draft = Layout(kind, segments, reverse, offset)
        indices = list(indices)
        if not indices or not all(type(i) is int and 0 <= i < draft.n for i in indices):
            self.end_zone_preview()
            return False
        self.end_color_preview()
        self.test = None
        logical = np.zeros((draft.n,3), np.float32)
        logical[indices] = np.asarray(rgb, np.float32) / 255.
        self._zone_preview = (self.dev, logical[draft.perm][:, CHANNELS[color_order]])
        return True

    def end_zone_preview(self):
        self._zone_preview = None

    def preview_color(self, rgb, draft):
        if self.paused or self.dev is None or not self.cfg["power"] or self.locked or self.sleeping:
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
    def effective_model(self):
        if self._output["output_type"] != "skydimo":
            return "custom"
        m = self.cfg["model"]
        if m == "auto":
            return self.detected_model or models.DEFAULT_MODEL
        return m

    def short_packets_permitted(self):
        # Always send the tail in Stable, even with an old opt-in in config.json.
        return bool(self.cfg["short_frames_enabled"] and self.dev is not None
                    and getattr(self.dev, "model", None) == "SKA134"
                    and profiles.current_profile(self.cfg) != "stable")

    def _layout_inputs(self):
        m = self.effective_model()
        generic = self._output["output_type"] != "skydimo"
        segments = self._output["generic_segments"] if generic else self.cfg["custom_segments"]
        if generic and (not isinstance(segments, list) or len(segments) != 4 or
                        not all(type(x) is int and 0 <= x <= 300 for x in segments)):
            segments = [0, 0, 0, 0]   # invalid settings leave the device disconnected
        return (m, tuple(segments), bool(self.cfg["reverse"]), int(self.cfg["offset"]),
                self._output["output_type"])

    def _ensure_layout(self):
        # Config replaces a placement as a unit. Never sort all points per tick.
        if (self.layout is not None and self._layout_inputs() == self._base_layout_key
                and self.cfg["led_placement"] is self._placement_source):
            return self.layout
        with self.cfg.lock:
            key = self._layout_inputs()
            m, segments, reverse, offset, _ = key
            if m == "custom":
                kind, segs = models.custom_kind(segments)
            else:
                kind, segs = models.lookup(m) or models.MODELS[models.DEFAULT_MODEL]
            if kind == "strip":
                segs = [sum(segs)]
            record = self.cfg["led_placement"]
            wire = placement.for_layout(record, key, kind, segs)
            layout = Layout(kind, segs, reverse, offset, placement=wire)
            self._reset_sync_history()
            if (self._xfade_from is not None and self.layout is not None
                    and key == self._base_layout_key and layout.n == self.layout.n):
                # A point edit must not finish an ongoing movie fade for
                # every LED. Reindex its anchor through the unchanged wire.
                previous = self.layout.perm[np.argsort(layout.perm)]
                self._xfade_from = self._xfade_from[previous]
                if self._last_logical is not None:
                    self._last_logical = self._last_logical[previous]
            else:
                self._last_logical = self._xfade_from = None
            self._sync_prev = None
            self._base_layout_key, self._placement_source = key, record
            self._layout_key = key if layout.placement is None else key + (layout.placement,)
            self.layout = layout
            return layout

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
            limit = self._output_limit(n)
            fps = min(limit, max(5, int(self.cfg["fps"])))
            rest = 1.0 / fps - (time.perf_counter() - t0)
            if rest > 0:
                time.sleep(rest)

    def _frame(self, now, dt):
        cfg = self.cfg
        # A scheduling stall is not a change of source or protection policy.
        self._captured_at = 0.
        if dt > .080 and cfg["fps"] >= 15:
            self._late_streak += 1
            self.diag["late_checks"] += 1
            self.diag["late_pairs"] += int(self._late_streak >= 2)
        else:
            self._late_streak = 0
        self._ensure_device(now)
        L = self._ensure_layout()
        n = L.n
        mode = cfg["mode"]

        test = self.test
        if test and now - test[1] > test[2]:
            self.test = test = None

        suspended = self.sleeping or (cfg["off_on_lock"] and self.locked)
        want_on = bool(cfg["power"]) and not suspended and not self.paused
        if self.locked or self.sleeping or not want_on or self.dev is None:
            self.end_color_preview()
            self.end_zone_preview()
        if self.paused or self.locked or self.sleeping:
            test = self.test = None
        zone = self._zone_preview
        if zone is not None:
            self.capture.allow_browser_check = False
            if zone[0] is self.dev and len(zone[1]) == n:
                level = max(0, min(64, int(255 * min(cfg["brightness"], cfg["brightness_limit"])/100)))
                data = np.rint(zone[1]*level).astype(np.uint8).tobytes()
                self._last_wire_context = None
                self.blink.clear()
                try:
                    stamp = time.perf_counter()
                    count = self.dev.send_frame(data, now, allow_short=False)
                    self.metrics.observe(None, 0., stamp, data if count else None, dt, cfg["fps"])
                    return count
                except (DeviceError, OSError) as exc:
                    self.end_zone_preview()
                    self._close_device(str(exc))
                    self.next_connect = now + 1.
                    return 0
            self.end_zone_preview()
        preview = self._color_preview
        if preview is not None:
            test = ("calibration", now, 1)
            mode = "sync"

        # --- recursos: captura de pantalla y audio
        need_capture = want_on and mode == "sync" and not test
        self.capture.allow_browser_check = bool(need_capture and not self.demo and not self.locked
                                              and self.dev is not None and cfg["sync_sampling"] == "auto")
        if not need_capture:
            self.sampling_reason = "unavailable"
            self.active_sampling = "edges"
        if self._restart_capture:
            self._restart_capture = False
            self.capture.stop()
            self.metrics.reset()
            self._reset_sync_history()
            self._sync_selection = self._sync_prev = self.border_crop = None
            self.preview_frame = None
            self.blink.clear()
        if need_capture:
            self._capture_last_need = now
            if self.capture.state == "idle":
                self.capture.start()
        elif self.capture.state != "idle" and (self.paused or suspended or now - self._capture_last_need > 3.0):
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
        elif self.audio.state != "idle" and (self.paused or suspended or now - self._audio_last_need > 3.0):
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
        elif mode == "sync" and not want_on:
            colors = self._last_logical if self._last_logical is not None else np.zeros((n,3), np.float32)
            self.preview_frame = None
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

        self._ska_balance = self.effective_model() == "SKA134" and mode == "sync"
        if self._profile_source is not cfg["color_profiles"] or self._profile_type != cfg["output_type"]:
            self._profile_source = cfg["color_profiles"]
            self._profile_type = cfg["output_type"]
            self._trims = calibration.table(calibration.current_profile(cfg))
        final, bright, gains = render_colors(colors, cfg, test, preview, self._ska_balance,
                                              self._trims, self._fade)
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
        if cfg["brightness_limit"] < 100:
            ceiling = max(0, min(255, int(255*cfg["brightness_limit"]/100)))
            final = np.minimum(final, ceiling)
        self.preview_colors = final

        if self.dev is None:
            if need_capture:
                self.metrics.observe(self._grab_id,self._captured_at,0.,None,dt,cfg["fps"])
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
            allow_short = (self.short_packets_permitted() and mode == "sync" and not test
                           and want_on and context == self._last_wire_context)
            submitted = time.perf_counter()
            sent = self.dev.send_frame(data, now, allow_short=allow_short)
            submitted = getattr(self.dev, "last_submit_at", submitted)
            wire = data if sent == n else getattr(self.dev, "_last_sent_frame", None)
            self.metrics.observe(self._grab_id if need_capture else None, self._captured_at,
                                 submitted, wire if sent else None, dt, cfg["fps"])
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
                    # Driver write completed. For a prefix the tail is an
                    # estimate only. There is no acknowledgement from the LEDs.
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
    def _sync(self, L, dt):
        cfg = self.cfg
        n = L.n
        selected = cfg["sync_sampling"]
        auto_hint, auto_reason = False, "unavailable"
        timed = getattr(self.capture, "timed_snapshot", None)
        paired = getattr(self.capture, "timed_site_snapshot", None)
        if (selected == "auto" and paired and "sync_snapshot" not in vars(self.capture)
                and "timed_snapshot" not in vars(self.capture)):
            (frame, sequence, fullscreen, self._focus_serial, self._captured_at,
             auto_hint, auto_reason) = paired()
        elif timed and "sync_snapshot" not in vars(self.capture):
            frame, sequence, fullscreen, self._focus_serial, self._captured_at = timed()
        else:
            frame, sequence, fullscreen, self._focus_serial = self.capture.sync_snapshot()
            self._captured_at = getattr(self.capture, "last_capture_at", 0.)
        self._grab_id = sequence if frame is not None else None
        self._blink_full = fullscreen
        if frame is None:
            self.sampling_reason = "unavailable"
            self.active_sampling = "edges"
            self.preview_frame = None
            self._black_since = self._panel = None
            self._dip_guard.reset()
            self._pending_sample = None
            self._last_raw = None
            prev = self._sync_prev if self._sync_prev is not None else np.zeros((n, 3), np.float32)
            self._sync_prev = prev * math.exp(-dt * 0.5)
            return self._sync_prev
        self.preview_frame = frame
        H, W = frame.shape[:2]
        region = cfg["sync_region"]
        manual_aspect = cfg["capture_aspect"] not in (None, "auto")
        if manual_aspect and region in ("auto", "movie"):
            region = "full"
        if selected == "auto":
            anime, self.sampling_reason = auto_hint, auto_reason
        else:
            anime = selected == "anime"
            self.sampling_reason = "manual"
        self.active_sampling = "anime" if anime else "edges"
        sampling_key = (anime, cfg["anime_depth"] if anime else None)
        if self._sampling_key is not None and self._sampling_key != sampling_key:
            # Preserve the focus anchor across automatic browser transitions.
            # Only the old spatial sampling decision has become invalid.
            self._pending_sample = self._pending_local = self._panel = None
            self._ramp = self._ui_reference = None
            self.blink.clear()
        self._sampling_key = sampling_key
        selection = (region, region == "auto" and (fullscreen or anime))
        token = (sequence, selection, self._layout_key)
        if self._pending_sample == token and self._sync_prev is not None:
            if (self._tick_time < self._pending_until and self._protection_enabled(dt)
                    and not self._dip_guard.deadline_due(self._tick_time)
                    and len(self._sync_prev) == n):
                # Keep sending full packets. A duplicate capture is not an
                # independent confirmation. Bound the wait for static DXGI.
                self._blink_mode = "repeat"
                self.diag["reused_pending"] += 1
                self.diag["last_reuse"] = time.strftime("%H:%M:%S")
                return self._sync_prev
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
                self.auto_view = dict(fullscreen=bool(fullscreen),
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
        elif (cfg["sync_blackborder"] or region == "movie") and not manual_aspect:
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
        if anime:
            from .anime import sample_anime
            c = sample_anime(frame, L, (x0, y0, x1, y1), depth, cfg["anime_depth"] / 100.)
        else:
            rectangles = L.rects(depth) * (cw, ch, cw, ch) + (x0, y0, x0, y0)
            c = sample_rectangles(frame, rectangles)
        if cfg["power"] and self.dev is not None and not self.locked and not self.sleeping:
            # Keep only recent edge averages in memory, before calibration.
            stamp = time.monotonic()
            self._raw_edges.append((stamp, c[L.perm].copy()))
            self._raw_edges = [x for x in self._raw_edges[-64:] if stamp-x[0] <= .430]

        c = adjust_samples(c, cfg)

        if self.dev is not None and not self.locked and not self.sleeping and n <= 1200:
            self._blink_zones = np.asarray(c, dtype="<f4").tobytes()
            self._blink_mode = "sample"
        return self._filter_zones(L, dt, c, fullscreen, region, token, H, W)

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
