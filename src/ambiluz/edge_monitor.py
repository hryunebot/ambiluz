"""Observe transmitted LED levels in wire order without retaining screen frames."""
from collections import deque
import time

import numpy as np


_WINDOW = .310
_MAX_GAP = .120
_EPS = 1e-9
_NAMES = ("left", "upper", "right", "bottom")


class EdgeMonitor:
    def __init__(self, diag):
        self.diag = diag
        self.history = deque()
        self.reset()
        diag.update(edge_events=[], left_events=0, right_events=0, upper_events=0, bottom_events=0)

    def reset(self):
        self.history.clear()
        self.layout = self._previous = None
        self._active = False

    def _setup(self, layout):
        self.reset()
        self.layout = layout
        self._side = layout.side[layout.perm]
        # Logical neighbours can sit on opposite ends of a rotated wire.
        wire = np.argsort(layout.perm)
        linked = layout.side[:-1] == layout.side[1:]
        self._pairs = wire[:-1][linked], wire[1:][linked]
        self._direction = np.zeros(layout.n, np.int8)
        self._base = np.zeros(layout.n, np.int16)
        self._peak = np.zeros(layout.n, np.int16)
        self._since = np.zeros(layout.n, np.float64)

    def watch(self, data, stamp, layout, grab, area, step, edges, fullscreen=None):
        if (layout is not self.layout or (self.history and
                not 0 < stamp - self.history[-1][0] <= _MAX_GAP + _EPS)):
            self._setup(layout)
        # Duration starts at the first displaced sample, not the earlier
        # baseline. Retain only timestamps and capture IDs for the frame count.
        while self.history and stamp - self.history[0][0] > _WINDOW + _EPS:
            self.history.popleft()
        self.history.append((stamp, grab))
        level = np.frombuffer(data, np.uint8).reshape(layout.n, 3).max(axis=1).astype(np.int16)
        before, self._previous = self._previous, level
        if before is None or np.array_equal(level, before):
            return

        if self._active:
            self._direction[stamp - self._since > _WINDOW + _EPS] = 0
        free = self._direction == 0
        difference = before - level
        # Preserve small flashes against deep black. Away from zero require
        # both absolute and proportional contrast, using the dominant channel.
        rise = free & (before <= 6) & (difference <= -8)
        dip = free & (((level <= 5) & (difference >= 8)) |
                      ((difference >= 24) & (level * 2 <= before)))
        start = rise | dip
        if self._active:
            self._finish(level, stamp, area, step, edges, fullscreen)
        if start.any():
            self._direction[rise] = 1
            self._direction[dip] = -1
            self._base[start] = before[start]
            self._peak[start] = level[start]
            self._since[start] = stamp
            self._active = True

    def _finish(self, level, stamp, area, step, edges, fullscreen):
        rising = self._direction > 0
        dipping = self._direction < 0
        np.maximum(self._peak, level, out=self._peak, where=rising)
        np.minimum(self._peak, level, out=self._peak, where=dipping)
        # Consume a return once even when a smooth ramp settles over many ticks.
        # Crossing past the band cancels the excursion without reporting it.
        delta = self._base - self._peak
        strong = (delta >= 24) & (self._peak * 2 <= self._base)
        tolerance = np.where(strong, np.maximum(3, self._base // 20), 3)
        done = ((rising & (level <= self._base + 3)) |
                (dipping & (level >= self._base - tolerance)))
        if not done.any():
            self._active = bool(self._direction.any())
            return
        self._direction[done] = 0
        self._active = bool(self._direction.any())
        returned = done & (np.abs(level - self._base) <= tolerance)
        up = returned & rising & (level <= 6) & (self._peak - level >= 8)
        dim = returned & dipping & ~strong & (self._peak <= 5) & (level - self._peak >= 8)
        relative = returned & dipping & strong
        if relative.any():
            # Only include members of a same-side pair. An isolated change
            # elsewhere on that side must not inflate the LED count.
            a, b = self._pairs
            both = relative[a] & relative[b]
            dim[a[both]] = True
            dim[b[both]] = True
        if up.any():
            self._report(up, "rise", stamp, area, step, edges, fullscreen)
        if dim.any():
            self._report(dim, "dip", stamp, area, step, edges, fullscreen)

    def _report(self, mask, kind, stamp, area, step, edges, fullscreen):
        peaks = np.abs(self._peak - self._base)
        for side, name in enumerate(_NAMES):
            idx = np.flatnonzero(mask & (self._side == side))
            if not len(idx):
                continue
            j = idx[peaks[idx].argmax()]
            since = self._since[j]
            logical = np.sort(self.layout.perm[idx])
            record = dict(time=time.strftime("%H:%M:%S"), side=name, kind=kind,
                          leds=int(len(idx)), adjacent=bool((np.diff(logical) == 1).any()),
                          first=int(idx[0]), last=int(idx[-1]), delta=int(peaks[j]),
                          ms=round((stamp - since) * 1000),
                          frames=len({g for t, g in self.history if since <= t < stamp}),
                          area=area, step=step)
            if fullscreen is not None:
                record["fullscreen"] = bool(fullscreen)
            if edges:
                recent = [c[idx] for t, c in edges
                          if t >= since - .05 and len(c) == self.layout.n]
                if len(recent) > 1:
                    record["raw_range"] = int(round(np.ptp(np.stack(recent), axis=0).max()))
            self.diag[name + "_events"] += 1
            self.diag["edge_events"] = (self.diag["edge_events"] + [record])[-12:]
