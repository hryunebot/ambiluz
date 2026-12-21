"""Manual RGB trims interpolated over a color wheel and a gray ramp."""
import numpy as np

ANCHORS = {
    "shadows": (32, 32, 32), "gray": (128, 128, 128), "white": (255, 255, 255),
    "red": (255, 0, 0), "orange": (255, 128, 0), "yellow": (255, 255, 0),
    "lime": (128, 255, 0), "green": (0, 255, 0), "spring": (0, 255, 128),
    "cyan": (0, 255, 255), "azure": (0, 128, 255), "blue": (0, 0, 255),
    "violet": (128, 0, 255), "magenta": (255, 0, 255), "rose": (255, 0, 128),
}


def normalize(profile):
    """Return a clean copy. Never share mutable dialog values with the engine."""
    result = {}
    for key in ANCHORS:
        values = profile.get(key) if isinstance(profile, dict) else None
        if not (isinstance(values, (list, tuple)) and len(values) == 3 and
                all(type(x) is int and -100 <= x <= 100 for x in values)):
            values = (0, 0, 0)
        result[key] = list(values)
    return result


def current_profile(cfg):
    profiles = cfg["color_profiles"]
    return normalize(profiles.get(cfg["output_type"]) if isinstance(profiles, dict) else None)


def save_profile(cfg, draft):
    old = cfg["color_profiles"]
    profiles = dict(old) if isinstance(old, dict) else {}
    profiles[cfg["output_type"]] = normalize(draft)
    with cfg.lock:
        cfg.set("color_profiles", profiles)
        try:
            cfg.save()
        except OSError:
            cfg.set("color_profiles", old)
            raise


def table(profile):
    if not profile:
        return None
    rows = np.asarray(list(normalize(profile).values()), dtype=np.float32)
    return rows if np.any(rows) else None


def correct(raw, balanced, trims):
    """Blend neutral trims by level and color trims by hue, before global brightness."""
    if trims is None:
        return balanced
    colors = np.clip(np.asarray(raw, dtype=np.float32), 0, 255)
    peak = colors.max(axis=1)
    span = peak - colors.min(axis=1)
    sat = span / np.maximum(peak, 1.e-6)
    red, green, blue = colors.T
    unit = np.maximum(span, 1.e-6)
    h = np.where(peak == red, (green - blue) / unit,
                 np.where(peak == green, 2 + (blue - red) / unit,
                          4 + (red - green) / unit))
    wheel = (h * 2) % 12
    index = np.floor(wheel).astype(np.int32)
    fraction = (wheel - index)[:, None]
    # The 30 degree patches are rounded to 8-bit values.
    fraction = np.where(fraction < .004, 0., np.where(fraction > .996, 1., fraction))
    color = trims[3 + index % 12] * (1 - fraction) + trims[3 + (index+1) % 12] * fraction
    gray = trims[0] + np.clip((peak-32)/96, 0, 1)[:, None] * (trims[1] - trims[0])
    gray += np.clip((peak-128)/127, 0, 1)[:, None] * (trims[2] - trims[1])
    correction = gray + (color-gray) * sat[:, None]
    return np.clip(balanced + correction * (.01 * peak[:, None]), 0, 255).astype(np.float32)
