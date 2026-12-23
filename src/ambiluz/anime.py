"""Stateless, edge-local anime sampling for the downscaled RGB image."""
from functools import lru_cache

import numpy as np

from .layout import LEFT, TOP, RIGHT, BOTTOM


def _integral(z, depth, reach):
    """Integral of a continuous falloff with zero weight at the inner limit.

    The two pieces interpolate densities by smoothstep. Each covered pixel
    receives the integral over its actual footprint, including partial pixels.
    """
    width = reach - depth
    if width <= 1.e-9:
        return np.clip(z / reach, 0., 1.)
    # Cap the influence of the deeper band. A narrow band gets less weight,
    # never a higher density than its neighbouring pixels at the edge.
    share = min(.4, width / (reach + depth))
    join = 2 * share / width
    outer = 2 * (1 - share) / depth - join
    u = np.clip(z / depth, 0., 1.)
    v = np.clip((z - depth) / width, 0., 1.)
    a = depth * (outer*u + (join - outer)*u**3*(1 - .5*u))
    b = width * join * (v - v**3*(1 - .5*v))
    return a + b


@lru_cache(maxsize=16)
def _plan(layout, bounds, depth, reach):
    """Cache geometry only. No pixel values survive a call."""
    x0, y0, x1, y1 = bounds
    plans = []
    for side in (LEFT, TOP, RIGHT, BOTTOM):
        ids = np.flatnonzero(layout.side == side)
        if not len(ids):
            continue
        vertical = side in (LEFT, RIGHT)
        near, far, start, stop = (x0, x1, y0, y1) if vertical else (y0, y1, x0, x1)
        extent = far - near
        forward = side in (LEFT, TOP)
        lo, hi = ((near, near + reach*extent) if forward
                  else (far - reach*extent, far))
        radial = slice(int(np.floor(lo)), int(np.ceil(hi)))
        tangent = slice(int(np.floor(start)), int(np.ceil(stop)))
        boundaries = np.arange(radial.start, radial.stop + 1)
        z = ((boundaries - near) if forward else (far - boundaries)) / extent
        weights = np.abs(np.diff(_integral(z, depth, reach)))
        # Pixel overlaps along the side. Assign the result in logical LED
        # order. Cable offset and reversal belong to the output stage only.
        pixels = np.arange(tangent.start, tangent.stop)
        if layout.placement is None:
            zones = np.linspace(start, stop, len(ids)+1)
            lower, upper = zones[:-1], zones[1:]
            if side in (LEFT, BOTTOM):
                ids = ids[::-1]
        else:
            a, b = layout.a0[ids], layout.a1[ids]
            if side in (LEFT, BOTTOM):
                a, b = 1. - b, 1. - a
            lower = start + (stop - start) * a
            upper = start + (stop - start) * b
        overlap = (np.minimum(upper[:, None], pixels + 1)
                   - np.maximum(lower[:, None], pixels))
        overlap = np.maximum(overlap, 0.) / (upper-lower)[:, None]
        plans.append((ids, vertical, radial, tangent, weights, overlap))
    return plans


def _broad(mask, size):
    """Mark pixels inside a contiguous run along the first axis."""
    count = len(mask) - size + 1
    runs = mask[:count].copy()
    for i in range(1, size):
        runs &= mask[i:i+count]
    keep = np.zeros_like(mask)
    for i in range(size):
        keep[i:i+count] |= runs
    return keep


def _sample_strip(strip, radial, tangent, size):
    # Work entirely within this side. Bright shapes with broad support
    # survive, as do saturated non-text colors and uniform white frames.
    r, g, b = strip.transpose(2, 0, 1)
    possible = (r >= 150) & (g >= 135)
    if size <= min(possible.shape) and possible.any():
        distance = np.maximum(r, g) - np.minimum(r, g)
        white = ((b >= 135) &
                 (np.maximum(np.maximum(r, g), b) - np.minimum(np.minimum(r, g), b) <= 60))
        yellow = (r >= 175) & (distance <= 75) & (b <= 115)
        ink = possible & (white | yellow)
        if ink.any() and not ink.all():
            solid = _broad(_broad(ink, size).T, size).T
            thin = ink & ~solid
            if thin.any():
                # Reject strokes, then renormalize each zone separately.
                # A small residual weight keeps the denominator nonzero.
                w = radial[:, None] * np.where(thin, .02, 1.)
                sums = np.einsum("ij,ijc->jc", w, strip)
                area = tangent @ w.sum(axis=0)
                return (tangent @ sums) / area[:, None]
    return tangent @ np.einsum("i,ijc->jc", radial, strip)


def sample_anime(frame, layout, bounds, depth, reach):
    """Sample active (x0, y0, x1, y1) edges as layout.n logical RGB values."""
    height, width = frame.shape[:2]
    x0, y0, x1, y1 = map(float, bounds)
    if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
        raise ValueError("Invalid active image bounds")
    reach = max(.20, min(.45, float(reach)))
    depth = max(.02, min(reach, float(depth)))
    size = max(4, min(7, round(min(x1 - x0, y1 - y0) * .075)))
    result = np.empty((layout.n, 3), np.float32)
    for ids, vertical, radial, tangent, weights, overlap in _plan(
            layout, (x0, y0, x1, y1), depth, reach):
        strip = (frame[tangent, radial].swapaxes(0, 1) if vertical
                 else frame[radial, tangent])
        result[ids] = _sample_strip(strip, weights, overlap, size)
    return result
