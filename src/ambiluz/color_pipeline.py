"""Calibrate logical RGB before wiring and the final channel ceiling."""
import numpy as np
from . import calibration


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


def adjust_samples(c, cfg):
    g = cfg["sync_gamma"] / 10.0
    if abs(g - 1.0) > 0.01:
        c = 255.0 * (np.clip(c, 0, 255) / 255.0) ** g
    sat = cfg["sync_saturation"] / 100.0
    if abs(sat - 1.0) > 0.01:
        gray = c.mean(axis=1, keepdims=True)
        c = np.clip(gray + (c - gray) * sat, 0, 255)
    lvl = cfg["sync_minlevel"] * 2.55
    c[c.max(axis=1) < lvl] = 0

    return c


def render_colors(colors, cfg, test, preview, ska_balance, trims, fade):
    bright = 1.0 if test and preview is None else cfg["brightness"] / 100.0
    gains = np.array([cfg["wb_r"], cfg["wb_g"], cfg["wb_b"]], np.float32) / 100.0
    # Preserve the original SKA134 tuning on that strip. Other outputs
    # start with the regular channel gains, not a wall-specific preset.

    if not test or preview is not None:
        balanced = sync_white_balance(colors, gains) if ska_balance else colors * gains
        balanced = calibration.correct(colors, balanced, preview[1] if preview is not None else trims)
    else:
        balanced = colors * gains
    final = np.clip(balanced * (fade * bright), 0, 255)
    return final, bright, gains
