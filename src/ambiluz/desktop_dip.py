"""Bound brief near-black and white desktop repaints before the normal sync filters."""
import time
import numpy as np

from .layout import LEFT, TOP, RIGHT, BOTTOM


def _require_group(mask, sides, scale):
    """Require a fraction of the actual edge, scaled by severity.

    A typical panel spans a larger fraction of a vertical edge. On short
    bars require at least two LEDs when available, to ignore lone icons.
    """
    for side in (LEFT, TOP, RIGHT, BOTTOM):
        part = sides == side
        size = np.count_nonzero(part)
        fraction = .19 if side in (LEFT, RIGHT) else .08
        minimum = min(size, max(2, round(size * fraction * scale)))
        if np.count_nonzero(mask & part) < minimum:
            mask[part] = False


def _edge_neighbors(mask, sides):
    """One sample on either side of a group, on this screen edge only."""
    neighbor = np.zeros_like(mask)
    same_side = sides[1:] == sides[:-1]
    neighbor[1:] |= mask[:-1] & same_side
    neighbor[:-1] |= mask[1:] & same_side
    return neighbor & ~mask


class DesktopDipGuard:
    def __init__(self, diag):
        self.diag = diag
        self.reset()
        diag.update(white_holds=0, white_returns=0, white_releases=0,
                    dip_holds=0, dip_returns=0, dip_fades=0, last_dip_guard=None,
                    last_dip_return=None, last_dip_fade=None)

    def reset(self):
        self.baseline = self.started = self.previous = self.key = self.provisional = None
        self.white_started = self.white_hold = self.releasing = self.white_boundary = None
        self.dark_boundary = None

    def _white_mask(self, samples, level, prev, active, now, sides, late_pair):
        """Block a broad, abrupt white repaint for at most 90 ms per LED."""
        minimum = samples.min(axis=1)
        running = self.white_started >= 0
        new = (~active & ~running & (minimum >= 220) & (prev <= 155)
               & (level - prev >= 80))
        if new.any():
            _require_group(new, sides, 2)
        if new.any():
            # Area sampling mixes the split-window boundary with its
            # neighbor. Include at most one near-neutral zone on this edge.
            edge = (_edge_neighbors(new, sides) & ~active & ~running &
                    (minimum - prev >= 30) & (level - minimum <= 28))
            self.white_boundary[new] = False
            self.white_boundary[edge] = True
            new |= edge
            self.white_started[new] = now
            # After repeated scheduler stalls, a whole uniform cut still
            # needs a confirmation but should not wait three more frames.
            self.quick_white = bool(late_pair and new.all() and np.ptp(samples) <= 6)
            self.diag["white_holds"] += 1
        recovered = running & np.where(self.white_boundary,
                                       (minimum - prev < 22) | (level - minimum > 40),
                                       (minimum < 195) | (level - prev < 50))
        expired = running & ~recovered & (now - self.white_started >= (0 if self.quick_white else .090))
        if recovered.any():
            self.diag["white_returns"] += 1
        if expired.any():
            self.diag["white_releases"] += 1
            self.releasing = expired
        self.white_started[recovered | expired] = -1.
        keep = self.white_started >= 0
        if not keep.any():
            return samples
        # Let the engine see the raw sample for its one-frame checks, but
        # never use a rejected white flash as the baseline of a dark dip.
        self.white_hold = keep
        baseline = samples.copy()
        baseline[keep] = self.previous[keep]
        return baseline

    def deadline_due(self, now):
        if self.white_hold is not None and (now - self.white_started[self.white_hold] >= .090).any():
            return True
        if self.provisional is not None:
            waiting = self.provisional & (self.started >= 0)
            return (now - self.started[waiting] >= .060).any()
        return False

    def apply(self, samples, now, key, sides, late_pair=False):
        self.white_hold = self.releasing = None
        level = samples.max(axis=1)
        uniform_dark = level.max() <= 32 and np.ptp(level) < 6
        if self.key != key or self.previous is None or uniform_dark:
            # A complete blackout follows the existing sync path.
            self.baseline = samples.copy()
            self.previous = samples
            self.started = np.full(len(samples), -1., dtype=np.float64)
            self.provisional = np.zeros(len(samples), dtype=bool)
            self.white_started = self.started.copy()
            self.quick_white = False
            self.white_boundary = np.zeros(len(samples), dtype=bool)
            self.dark_boundary = np.zeros(len(samples), dtype=bool)
            self.key = key
            return samples

        active = self.started >= 0
        prev = self.previous.max(axis=1)
        new = (~active & (prev >= 34) & (level <= 22) &
               (level <= prev * 0.48) & (prev-level >= 22))
        # A repaint can go through a single neutral gray frame before
        # turning black. Only give a broad, steep fall this short grace.
        mid = (~active & (prev >= 56) & (level > 22) & (level <= 32)
               & (level <= prev*.54) & (level - samples.min(axis=1) <= 12))
        if mid.any():
            _require_group(mid, sides, 3)
            new |= mid
        if new.any():
            # Don't latch an isolated animated icon, text or pointer.
            _require_group(new, sides, 1)
        if new.any():
            # A zone straddling a window boundary sees a partial dimming
            # rather than black. Only extend a confirmed dark group once,
            # when the adjacent sample took a sharp drop of the same hue.
            edge = (_edge_neighbors(new & ~mid, sides) & ~new & ~active &
                    (prev >= 34) & (prev - level >= 20) & (level <= prev * .62))
            if edge.any():
                ratio = level[edge] / prev[edge]
                delta = samples[edge] - self.previous[edge] * ratio[:, None]
                edge[edge] = np.abs(delta).max(axis=1) <= 12
            self.dark_boundary[new] = False
            self.dark_boundary[edge] = True
            new |= edge
            # A stable dark UI replacing a strongly colored pane is unlike
            # a blank repaint. Confirm the pane on the shorter 60 ms path.
            colored = (new & (prev >= 55) & (np.ptp(self.previous, axis=1) >= 30)
                       & ((level >= 16) | ((level >= 10) & (np.ptp(samples, axis=1) >= 5))))
            if colored.any():
                _require_group(colored, sides, 2)
            self.provisional[new] = (mid | colored)[new]
            self.started[new] = now
            self.baseline[new] = self.previous[new]
            self.diag["dip_holds"] += 1
            self.diag["last_dip_guard"] = dict(
                time=time.strftime("%H:%M:%S"),
                left=int((new & (sides==LEFT)).sum()), right=int((new & (sides==RIGHT)).sum()),
                upper=int((new & (sides==TOP)).sum()), bottom=int((new & (sides==BOTTOM)).sum()),
                peak_before=int(prev[new].max()),
                peak_during=int(level[new].max()))
        self.previous = self._white_mask(samples, level, prev, active, now, sides, late_pair)
        if not (new.any() or active.any()):
            return samples
        elapsed = now - self.started
        # Never restart the clock on a repeated frame or on a persistent dark panel.
        # If the intermediate surface collapses to black, keep protecting
        # the original bright edge for the full repaint interval.
        if self.provisional.any():
            blank = ((level < 10) | ((level < 16) & (np.ptp(samples, axis=1) < 5))
                     | (np.ptp(self.baseline, axis=1) < 30))
            self.provisional[blank & (level <= 22)] = False
        gray_done = active & self.provisional & (elapsed >= .060)
        # A retained boundary sample may stay above 32 even with half
        # its area black. Use the relative recovery threshold in that case.
        recovered = gray_done | (active & (((level > 32) & ~self.dark_boundary)
                                            | (level >= self.baseline.max(axis=1)*.65)))
        expired = active & (elapsed >= .265)
        if (recovered & (elapsed <= .180)).any():
            self.diag["dip_returns"] += 1
            self.diag["last_dip_return"] = time.strftime("%H:%M:%S")
        if expired.any():
            self.diag["dip_fades"] += 1
            self.diag["last_dip_fade"] = time.strftime("%H:%M:%S")
        # This ramp already fades the persistent dark area. Don't ask
        # the generic single-frame and local filters to delay it again.
        dark_release = gray_done | (active & ~recovered & (elapsed > .180))
        self.releasing = dark_release if self.releasing is None else self.releasing | dark_release
        self.started[expired | recovered] = -1.
        keep = self.started >= 0
        if not keep.any():
            return samples
        result = samples.copy()
        a = np.clip((elapsed[keep]-.180)/.085,0,1)[:,None]
        result[keep] = self.baseline[keep]*(1-a) + samples[keep]*a
        return result
