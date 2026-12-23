"""Temporal policies on logical zones and the transmitted sequence."""
import time
import numpy as np


class SignalFilters:
    def _reset_sync_history(self):
        # A new layout can have the same number of LEDs but a different
        # physical ordering. Never compare frames across these boundaries.
        self._black_since = self._ui_reference = self._panel = None
        self._pending_local = None
        self._dark_pending = None
        self._chroma_change = self._chroma_release = None
        self._motion_steps = self._motion_release = None
        self._desktop = False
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
                and not self.locked and not self.sleeping)

    def _check_chroma(self, samples, previous, token, layout):
        """A translucent viewer changes saturation without necessarily going dark.

        Require a coordinated shift across both halves, then verify on a
        distinct sample. Only the focus filter can release
        early. Power, white flashes and the desktop black guard still win.
        """
        now = self._tick_time
        pending = self._chroma_change
        self._chroma_change = None
        if previous is None or samples.shape != previous.shape:
            self._chroma_release = None
            return
        # Foreground messages can arrive a capture before or after the pixels.
        switching = (self._focus_state is not None and self._focus_state[1] != self._focus_serial)
        active = self._focus_start is not None and 0 <= now-self._focus_start < .16
        if pending is not None and (switching or active):
            start, last, saved, direction, changed, old = pending
            if now-start <= .1 and token[1:] == last[1:]:
                if token == last:
                    self._chroma_change = pending
                    return
                still = (((np.ptp(samples, axis=1)-old)*direction >= 8)
                         & (samples.max(axis=1) >= 12) & (samples.min(axis=1) < 195))
                stable = (np.abs(saved-samples).max(axis=1) <= 25) & still & changed
                if self._both_halves(stable, layout):
                    self._chroma_release = (self._focus_serial, now, stable)
                    return
        if self._quick_chroma(now):
            return
        old = np.ptp(previous, axis=1)
        diff = np.ptp(samples, axis=1) - old
        if np.count_nonzero(np.abs(diff) >= 10) < len(samples)*.52:
            return
        valid = ((samples.max(axis=1) >= 12) & (previous.max(axis=1) >= 12)
                 & (samples.min(axis=1) < 195) & (previous.min(axis=1) < 195))
        for direction in (-1, 1):
            changed = valid & (direction * diff >= 10)
            if self._both_halves(changed, layout):
                self._chroma_change = (now, token, samples, direction, changed, old)
                break

    @staticmethod
    def _both_halves(mask, layout):
        return (np.count_nonzero(mask) >= max(4, len(mask)*.52) and
                all(np.count_nonzero(mask & side) >= max(1, np.count_nonzero(side)*.38)
                    for side in layout.halves))

    def _quick_chroma(self, now):
        event = self._chroma_release
        return (event is not None and event[0] == self._focus_serial
                and 0 <= now - event[1] < .225)

    def _window_motion(self, samples, previous, token, layout):
        """Three distinct, coherent steps during a desktop window animation.

        A single pane can move while an alert pops up on the opposite
        side. Confirm motion separately in physical screen coordinates.
        """
        now = self._tick_time
        switching = self._focus_state is not None and self._focus_state[1] != self._focus_serial
        age = 0. if switching else (1. if self._focus_start is None else now-self._focus_start)
        if (not self._desktop or not 0 <= age < .155 or previous is None
                or samples.shape != previous.shape or self._quick_chroma(now)):
            self._motion_steps = None
            if not self._desktop or previous is None or switching:
                self._motion_release = None
            return
        if switching:
            self._motion_steps = self._motion_release = None
        prior = self._motion_steps
        if prior is not None and prior[0] == token:
            return
        change = np.ptp(samples, axis=1) - np.ptp(previous, axis=1)
        valid = ((samples.max(axis=1) >= 32) & (previous.max(axis=1) >= 32)
                 & (samples.min(axis=1) < 190) & (previous.min(axis=1) < 190)
                 & (np.ptp(samples, axis=1) >= 14) & (np.ptp(previous, axis=1) >= 14))
        steps = np.where(valid & (np.abs(change) >= 5), np.sign(change), 0.).astype(np.int16)
        history = []
        if prior is not None and token[1:] == prior[0][1:] and 0 < now-prior[1] <= .070:
            history = prior[2][-2:]
        history.append((steps, change, valid))
        self._motion_steps = (token, now, history)
        if len(history) < 3 or self._motion_release is not None:
            return
        directions = np.stack([item[0] for item in history])
        total = sum(item[1] for item in history)
        valid = np.logical_and.reduce([item[2] for item in history])
        ready = np.zeros(len(samples), bool)
        for half in layout.halves:
            size = np.count_nonzero(half)
            for sign in (-1, 1):
                # With zoom, the boundary sweeps across zones. Not every
                # individual LED changes on all three grabs.
                mask = half & valid & (total * sign >= 15) & (directions * sign >= 0).all(axis=0)
                if np.count_nonzero(mask) < max(6, .75*size):
                    continue
                if (np.count_nonzero(directions[:,mask] == sign, axis=1) < max(3, size*.1)).any():
                    continue
                span = np.ptp(layout.pos[mask], axis=0)
                if span[0] >= .30 and span[1] >= .60:
                    ready |= mask
        if ready.any():
            self._motion_release = (self._focus_serial, now, ready)

    def _on_switch(self, target, now, key):
        state = self._focus_state
        if state is None or state[0] != key:
            self._focus_start = None
            self._fall_candidate = self._fast_fall = None
            self._dark_focus = False
            self._focus_candidate = None
            self._focus_state = (key, self._focus_serial, target, target)
            return target
        _, serial, previous, anchor = state
        if serial != self._focus_serial:
            self._focus_start = now
            self._fall_candidate = self._fast_fall = None
            self._dark_focus = False
            self._focus_candidate = None
            anchor = previous
            self.diag["switches"] += 1
            self.diag["last_switch"] = time.strftime("%H:%M:%S")
        age = now - self._focus_start if self._focus_start is not None else 1.0
        if age < 0.220:
            # Keep sending full packets even while Windows changes focus.
            self.diag["focus_ticks"] += 1
            # Stable, near-full-screen changes to/from a dark overlay need
            # less hold than a partial repaint. Require two distinct captures.
            if not self._dark_focus and age < .111:
                low = np.minimum(anchor.max(axis=1), target.max(axis=1)) <= 35
                large = np.abs(target - anchor).max(axis=1) >= 24
                broad = np.count_nonzero(low & large) >= len(target) * .76
                candidate = self._focus_candidate
                if broad and candidate is not None and candidate[0] != self._grab_id:
                    similar = np.abs(target - candidate[1]).max(axis=1) <= 24
                    self._dark_focus = np.count_nonzero(similar & low & large) >= len(target) * .72
                self._focus_candidate = (self._grab_id, target) if broad else None
            delay = .045 if self._dark_focus else .115
            weight = min(1., max(0.0, (age - delay) / .105))
            weight = weight**2 * (3.0 - 2.0 * weight)
            if self._quick_chroma(now):
                weight = max(weight, min(1., .6 + (now-self._chroma_release[1])*13))
            self._step = "hold" if weight == 0 else "blend"
            if self._desktop and age < .17:
                # Windows panes and title bars may settle on different grabs.
                # Confirm each falling group separately, leaving other LEDs
                # (including any late popup on the opposite edge) untouched.
                bright = anchor.max(axis=1)
                dim = target.max(axis=1)
                fall = ((bright >= 52) & (np.ptp(anchor, axis=1) >= 23)
                        & (dim <= 96) & (dim <= bright*.76) & (bright-dim >= 18))
                needed = max(4, int(np.ceil(len(target)*.22)))
                if np.count_nonzero(fall) >= needed:
                    prior = self._fall_candidate
                    # The dip guard may already have confirmed a dark pane.
                    released = self._dip_guard.releasing
                    ready = fall & released if released is not None else np.zeros_like(fall)
                    if prior is not None and prior[0] != self._grab_id:
                        ready |= fall & prior[1] & (np.abs(target - prior[2]).max(axis=1) <= 24)
                    if np.count_nonzero(ready) >= needed:
                        if self._fast_fall is None:
                            self._fast_fall = np.full(len(target), np.inf)
                        self._fast_fall[ready] = np.minimum(self._fast_fall[ready], now)
                    self._fall_candidate = (self._grab_id, fall, target)
                else:
                    self._fall_candidate = None
            motion = self._motion_release
            if (motion is not None and motion[0] == self._focus_serial and self._desktop
                    and 0 <= now-motion[1] < .220 and len(motion[2]) == len(target)):
                if self._fast_fall is None:
                    self._fast_fall = np.full(len(target), np.inf)
                self._fast_fall[motion[2]] = np.minimum(self._fast_fall[motion[2]], motion[1])
                self._step = "blend"
            factors = None
            if self._fast_fall is not None:
                factors = np.clip(.55 + (now-self._fast_fall)*15, weight, 1.)
            if self._quick_chroma(now):
                _, stamp, mask = self._chroma_release
                if len(mask) == len(target):
                    if factors is None:
                        factors = np.full(len(target), weight)
                    fraction = min(1., .79 + (now-stamp)*7)
                    factors[mask] = np.maximum(factors[mask], fraction)
            if factors is not None:
                weight = factors.astype(target.dtype)[:,None]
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
        # A short bright UI overlay spans neighbours. The old acceleration
        # made precisely those changes the fastest. Ignore the accelerators
        # only on the affected run, not across a film or an entire scene cut.
        if self._desktop and np.count_nonzero(keep) >= 3:
            local_area = coverage <= .4
            if not local_area[keep].all():
                local_area |= self.layout.corner_patch(delta >= 18)
            rising = (target.max(axis=1) - anchor.max(axis=1) >= 29) & local_area
            connected = np.abs(np.diff(self.layout.side)) <= 1
            triple = (rising[1:-1] & rising[:-2] & rising[2:]
                      & connected[:-1] & connected[1:])
            if triple.any():
                cluster = np.zeros_like(rising)
                cluster[1:-1] = triple
                local = self.layout.neighbors(self.layout.neighbors(cluster))[keep]
                fraction[local] = np.interp(age[keep][local], [0, 1/30, 2/30, 3/30, 4/30],
                                            [.12, .15, .28, .62, 1.])
                # Start real panels immediately after confirmation. Limit the
                # first two steps in absolute RGB units, avoiding a long dwell
                # on medium-contrast panels or a flash on intense white ones.
                pulse_age = age[keep][local]
                headroom = np.interp(pulse_age, [0, 1/30, 2/30, 3/30, 4/30],
                                     [12., 16., 80., 175., 255.])
                fraction[local] = np.minimum(fraction[local], headroom/delta[keep][local])
                self.diag["overlay_ticks"] += 1
        # A confirmed change already has a focus blend. Do not also wait
        # four frames for the local ramp, or accelerate unrelated new alerts.
        event = self._chroma_release if self._quick_chroma(now) else self._motion_release
        if event is not None:
            serial, stamp, mask = event
            if serial == self._focus_serial and 0 <= now-stamp <= .145 and len(mask) == len(target):
                confirmed = mask[keep] & (started[keep] <= stamp)
                fraction[confirmed] = np.maximum(fraction[confirmed],
                                                  min(1., .94 + (now-stamp)*2))
        result = target.copy()
        result[keep] = anchor[keep] + (target[keep] - anchor[keep]) * fraction[:, None]
        # A neighbouring zone can turn an isolated highlight into a group
        # on the next tick. Its new, slower ramp must not run backwards.
        if self._desktop:
            from_black = keep & (anchor.max(axis=1) <= 12)
            if from_black.any():
                lo = np.minimum(previous[from_black], target[from_black])
                hi = np.maximum(previous[from_black], target[from_black])
                result[from_black] = np.clip(result[from_black], lo, hi)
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
        if samples and (stamp - samples[-1][0] > .120 or stamp < samples[-1][0]):
            samples.clear()
        # Once a pulse has ended, its middle cannot become the anchor of
        # an inverse pulse. Keep independent baselines for unaffected LEDs.
        if not samples:
            if not hasattr(self, "_pulse_floor"):
                self._pulse_floor = {}
            self._pulse_floor[before] = np.full(self.layout.n, -np.inf)
        floor = self._pulse_floor[before]
        # A return excursion needs a large last step. Static scenes need
        # no comparisons against the rest of the history.
        if len(samples) >= 2 and np.abs(current - samples[-1][1]).max() >= 30:
            previous = samples[-1][1]
            events = np.zeros(self.layout.n, dtype=bool)
            delta = 0
            remaining = 0
            if before:
                sent = np.frombuffer(actual, np.uint8).reshape(self.layout.n, 3).astype(np.int16)
            # Retain the anchor immediately before the first affected packet.
            # Duration starts at that first affected packet, not its anchor.
            for index, (old_time, old) in enumerate(samples[:-1]):
                if stamp - samples[index + 1][0] > .310 + 1e-9:
                    continue
                same = (old_time >= floor) & (np.abs(current - old).max(axis=1) <= 10)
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
                floor[events] = stamp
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
        while len(samples) > 2 and stamp - samples[1][0] > .310 + 1e-9:
            del samples[0]
        del samples[:-64]

    def _gray_panel(self, raw, previous, token, layout):
        """Confirm broad neutral desktop repaints that bypass local coverage.

        A fresh capture normally confirms the panel. While changing windows
        allow 180 ms for the temporary grey surface to disappear. Never freeze
        the other window, a global cut, or non-neutral video.
        """
        now = self._tick_time
        level = raw.max(axis=1)
        if self._panel is not None:
            start, seen, mask, anchor, switched = self._panel
            self._panel = None
            mask &= ((level >= 33) & (level <= 64)
                     & (level <= .73 * anchor.max(axis=1))
                     & (level - raw.min(axis=1) <= 12))
            if mask.any() and now - start < .180 and (switched or seen == token):
                self._panel = (start, seen, mask, anchor, switched)
                return mask
            return None
        prev = previous.max(axis=1)
        mask = ((level >= 33) & (level <= 64) & (prev - level >= 18)
                & (level <= .73 * prev))
        if mask.sum() < 3 or mask.sum() > len(level) * .65:
            return None
        mask &= (level - raw.min(axis=1) <= 12)
        mask &= np.abs(previous - self._sync_prev).max(axis=1) < 10
        if mask.sum() < 3:
            return None
        # A narrow patch already follows the ordinary local confirmation path.
        mask &= layout.changed_fraction(mask) > .40
        if mask.sum() < 3:
            return None
        switched = ((self._focus_state is not None and self._focus_state[1] != self._focus_serial)
                    or (self._focus_start is not None and 0 <= now - self._focus_start < .220))
        self._panel = (now, token, mask, previous, switched)
        self.diag["panel_holds"] += 1
        return mask

    def _from_dark(self, samples, token, context):
        """Reject a one-capture color flash before it can become a dip baseline."""
        pending = getattr(self, "_dark_pending", None)
        self._dark_pending = None
        previous = self._last_raw
        if previous is None or self._sync_prev is None or previous.shape != samples.shape:
            return samples
        # Only a large patch rising from settled black on the desktop.
        # White reloads and partial highlights have their own policies.
        dark = previous.max(axis=1) <= 12
        floor = max(4, int(np.ceil(len(samples) * .32)))
        if np.count_nonzero(dark) < floor:
            return samples
        rise = (dark & (self._sync_prev.max(axis=1) <= 12)
                & (samples.max(axis=1) >= 55) & (np.ptp(samples, axis=1) >= 30))
        if np.count_nonzero(rise) < floor:
            return samples
        deadline = self._tick_time + .060
        if pending is not None and pending[0] == context:
            _, last, expiry, waiting = pending
            if last != token or self._tick_time >= expiry:
                rise &= ~waiting
            else:
                deadline = expiry
        if not rise.any():
            return samples
        self._dark_pending = (context, token, deadline, rise)
        out = samples.copy()
        out[rise] = previous[rise]
        return out

    def _filter_zones(self, L, dt, c, fullscreen, region, token, H, W):
        """Shared path for captured and offline LED samples."""
        cfg = self.cfg
        n = L.n
        # A tab repaint can black out an entire panel while the window
        # handle stays the same. Check it before delayed/local smoothing.
        protected = self._protection_enabled(dt)
        expired = protected and self._pending_sample == token and self._tick_time >= self._pending_until
        release = self._pending_local if expired else None
        self._pending_sample = self._pending_local = None
        if expired:
            self.diag["pending_expired"] += 1
        self._desktop = (protected and cfg["sync_region"] == "auto" and not fullscreen
                         and region == "full" and self._fade >= 1.0 and self._xfade_from is None)
        if self._desktop:
            context = (self._layout_key, self._unlock_generation, cfg["monitor"], H, W)
            c = self._from_dark(c, token, context)
            c = self._dip_guard.apply(c, self._tick_time, context, L.side,
                                      late_pair=self._late_streak >= 2)
        else:
            self._dark_pending = None
            self._panel = None
            self._dip_guard.reset()
        if release is not None and len(release) == n:
            # Static DXGI can leave a single sample indefinitely. On expiry
            # release just its pending zones, without a second ramp delay.
            guard = self._dip_guard
            guard.releasing = release if guard.releasing is None else guard.releasing | release

        # Confirm abrupt local changes on a fresh capture. A normal scene cut
        # changes many zones and goes through immediately. No frame history on disk.
        raw = c
        previous = self._last_raw
        if protected and cfg["sync_region"] == "auto" and region == "full":
            # A window can report fullscreen one capture after its pixels
            # changed. Match the sampled geometry, not that Win32 flag.
            geometry = (token[0], self._layout_key, H, W, cfg["monitor"],
                        self._unlock_generation, getattr(self, "_sampling_key", None))
            self._check_chroma(raw, previous, geometry, L)
            self._window_motion(raw, previous, geometry, L)
        else:
            self._chroma_change = self._chroma_release = None
            self._motion_steps = self._motion_release = None
        blank = float(c.max()) <= 5.0
        if blank:
            self.diag["blank_input"] += 1
        if not self._desktop:
            self._ui_reference = None
        if not blank or not self._desktop:
            self._black_since = None
        elif self._black_since is None:
            self._black_since = self._tick_time
            self._quick_black = self._late_streak >= 2
        if (protected and previous is not None and previous.shape == c.shape
                and self._sync_prev is not None and self._sync_prev.shape == c.shape):
            transition = (np.abs(raw - previous).max(axis=1) > 18)
            panel = None
            if self._desktop and (self._panel is not None or transition.any()):
                panel = self._gray_panel(raw, previous, token, L)
            # A page reload may leave the browser sidebar or title bar dark.
            white_flash = (raw.mean() > previous.mean() + 60 and previous.mean() < 150
                           and self._sync_prev.mean() < 150
                           and np.count_nonzero(raw.min(axis=1) >= 220) >= max(1, n // 2))
            white = self._dip_guard.white_hold
            # Keep the legacy first-frame check for a whole page. On split
            # desktops the other window must still be free to change color.
            if white is not None and np.count_nonzero(white) < n * .65:
                white_flash = False
            # A second black desktop capture can still be a repaint.
            # Bound confirmation by elapsed wall time, never extend on repeats.
            extra_blank = (blank and self._black_since is not None and not self._quick_black and
                           self._tick_time-self._black_since < .050 and self._sync_prev.max() > 18)
            if extra_blank and previous.max() <= 18:
                self.diag["desktop_blank_holds"] += 1
            if white_flash or extra_blank or (blank and previous.max() > 18 and self._sync_prev.max() > 18):
                c = self._sync_prev.copy()
            elif transition.any():
                # Do not let activity in one half disable confirmation in the other.
                local = L.changed_fraction(transition) <= .40
                if self._desktop and not local[transition].all():
                    local |= L.corner_patch(transition)
                transition &= local
                stable = (np.abs(previous - self._sync_prev).max(axis=1) < 10)
                # Include partial boundary pixels from the same UI element.
                hold = L.neighbors(transition) & stable
                # If a short overlay has already gone, confirming the return
                # by holding the *bright* sample one more tick amplifies it.
                # Compare in uncalibrated RGB rather than the wall's gains.
                if self._desktop and hold.any():
                    prior = getattr(self, "_ui_reference", None)
                    if prior is not None and self._tick_time-prior[0] < .145 and prior[1].shape == raw.shape:
                        returned = (np.abs(raw-prior[1]).max(axis=1) <= 10)
                        hold &= ~(prior[2] & returned)
                    rising = hold & (raw.max(axis=1)-previous.max(axis=1) >= 24)
                    if rising.sum() >= 3:
                        self._ui_reference = (self._tick_time, previous.copy(), L.neighbors(rising))
                if self._dip_guard.releasing is not None:
                    hold &= ~self._dip_guard.releasing
                if hold.any():
                    c = raw.copy()
                    c[hold] = self._sync_prev[hold]
                    self._pending_local = hold
            if panel is not None:
                if c is raw:
                    c = raw.copy()
                c[panel] = self._sync_prev[panel]
            if white is not None:
                if c is raw:
                    c = raw.copy()
                c[white] = self._sync_prev[white]
            if c is not raw:
                self._pending_sample = token
                local_wait = self._pending_local is not None or panel is not None
                self._pending_until = self._tick_time + (.180 if local_wait else .080)
                if panel is not None:
                    self._pending_until = min(self._pending_until, self._panel[0] + .180)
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
