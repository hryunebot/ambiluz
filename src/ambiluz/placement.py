"""Per-wire LED positions, independent of color order and the serial driver."""
from math import isfinite

import numpy as np


def validate(data, n):
    """Strict wire list. Identical centres share samples, never a wire index."""
    if type(n) is not int or not 1 <= n <= 1200 or type(data) is not list or len(data) != n:
        raise ValueError("Invalid LED count")
    result = []
    for pair in data:
        if type(pair) is not list or len(pair) != 2:
            raise ValueError("Invalid LED position")
        side, t = pair
        if (type(side) is not int or not 0 <= side <= 3 or type(t) not in (int, float)
                or not 0 <= t <= 1 or not isfinite(t)):
            raise ValueError("Invalid LED position")
        result.append([side, float(t)])
    return result


def is_custom(layout):
    return layout is not None and layout.placement is not None


def defaults(layout):
    """Factory geometry, applying the original direction and shift exactly once."""
    return [list(pair) for pair in layout.stock_points]


def points(layout):
    return [list(pair) for pair in (layout.placement or layout.stock_points)]


def _geometry(positions, stock):
    """Stable clockwise logical indices, inverse wire order and local intervals."""
    order = sorted(range(len(positions)), key=positions.__getitem__)
    side = np.array([positions[i][0] for i in order], dtype=np.int8)
    mid = np.array([positions[i][1] for i in order], dtype=np.float64)
    # Cap the sample radius at 3/4 of the reference pitch. A moved LED
    # cannot collect the whole unused bottom edge or span a physical gap.
    counts = np.bincount([s for s, t in stock], minlength=4)
    lo, hi = np.empty_like(mid), np.empty_like(mid)
    pitch = np.empty_like(mid)
    for s in range(4):
        ids = np.flatnonzero(side == s)
        if not ids.size:
            continue
        centres, inverse = np.unique(mid[ids], return_inverse=True)
        step = 1. / max(8, counts[s] or counts[(s+2) % 4], len(centres))
        gaps = np.diff(centres)
        nearest = np.minimum(np.r_[np.inf, gaps], np.r_[gaps, np.inf])
        # A tiny floor keeps integration non-degenerate for coincident or
        # arbitrarily close drag coordinates and positions at an endpoint.
        radius = np.clip(.5 * nearest, 1.e-4, .75 * step)[inverse]
        lo[ids] = np.maximum(0., mid[ids] - radius)
        hi[ids] = np.minimum(1., mid[ids] + radius)
        pitch[ids] = step
    same = (side[1:] == side[:-1]) & (np.diff(mid) <= 1.5 * pitch[:-1] + 1.e-9)
    corner = (np.diff(side) == 1) & (hi[:-1] >= 1.-1.e-9) & (lo[1:] <= 1.e-9)
    wrap = bool(side[0] == 0 and side[-1] == 3 and lo[0] <= 1.e-9 and hi[-1] >= 1.-1.e-9)
    return side, mid, lo, hi, np.argsort(order), same | corner, wrap


def _binding(key, kind, segments):
    model, _, reverse, offset, output = key
    return dict(model=model, output=output, kind=kind, segments=list(segments),
                reverse=reverse, offset=offset)


def valid_record(record):
    """Normalise a persisted record, rejecting any partially invalid mapping."""
    from .layout import SIDES
    if record is None:
        return None
    if not isinstance(record, dict) or set(record) != {
            "model", "output", "kind", "segments", "reverse", "offset", "points"}:
        raise ValueError("Invalid placement")
    model, output = record["model"], record["output"]
    kind, segments = record["kind"], record["segments"]
    if (type(model) is not str or not 1 <= len(model) <= 64
            or output not in ("skydimo", "adalight", "wled")
            or type(kind) is not str or kind not in SIDES or type(segments) is not list
            or len(segments) != len(SIDES[kind])
            or any(type(v) is not int or not 0 <= v <= 1200 for v in segments)
            or type(record["reverse"]) is not bool or type(record["offset"]) is not int):
        raise ValueError("Invalid placement")
    return dict(record, segments=segments[:], points=validate(record["points"], sum(segments)))


def for_layout(record, key, kind, segments):
    if record is None:
        return None
    try:
        record = valid_record(record)
    except ValueError:
        return None
    positions = record.pop("points")
    return positions if record == _binding(key, kind, segments) else None


def save(cfg, engine, layout, points_or_None):
    """Persist a detached draft. Only the engine swaps layouts, between frames."""
    with cfg.lock:
        key = engine._layout_inputs()
        if (layout is None or engine.cfg is not cfg or engine.layout is not layout
                or key != engine._base_layout_key or engine._pending_output is not None
                or engine._placement_source is not cfg["led_placement"]
                or key[-1] != cfg["output_type"]
                or (key[-1] != "skydimo" and list(key[1]) != cfg["generic_segments"])):
            raise ValueError("Layout changed")
        record = None
        if points_or_None is not None:
            clean = validate(points_or_None, layout.n)
            if clean != defaults(layout):
                record = dict(_binding(key, layout.kind, layout.segments), points=clean)
                valid_record(record)
        previous, dirty, version = cfg["led_placement"], cfg.dirty, cfg.version
        cfg.set("led_placement", record)
        try:
            cfg.save()
        except OSError:
            cfg.data["led_placement"], cfg.dirty, cfg.version = previous, dirty, version
            raise
