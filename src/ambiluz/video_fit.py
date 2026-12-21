"""Offline calibration from two time series of ROI averages, never video pixels.

Error is total variation distance between the two normalized RGB vectors,
in percent. A second recording is measured by the very same function.
"""
import numpy as np

from .calibration import ANCHORS, normalize

STEPS = ("black", "gray", "black", *ANCHORS, "gray", "black")
PERIOD = 1.2
_LENGTH = PERIOD * len(STEPS)
_REFERENCE = np.array([ANCHORS.get(k, (0, 0, 0)) for k in STEPS], float) / 255.
_BLACK = [0, 2, len(STEPS)-1]
_GRAY = [1, 4, len(STEPS)-2]
_WHEEL = slice(6, -2)


def _inputs(t, screen, wall):
    try:
        t, screen, wall = (np.asarray(x, dtype=float) for x in (t, screen, wall))
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError("invalid") from exc
    if (t.ndim != 1 or screen.shape != (len(t), 3) or wall.shape != screen.shape
            or not np.isfinite(t).all() or np.any(t < 0) or np.any(np.diff(t) <= 0)
            or any(not np.isfinite(a).all() or a.min(initial=0) < 0 or a.max(initial=0) > 255
                   for a in (screen, wall))):
        raise ValueError("invalid")
    if len(t) < 5 * _LENGTH or t[-1]-t[0] < _LENGTH-.23:
        raise ValueError("short")
    return t, screen, wall


def _find_start(t, screen):
    # Fit the complete known pattern, independently of channel gains, at
    # 25 ms spacing. Timestamp interpolation handles variable frame rates.
    hi = min(30.15, t[-1] - _LENGTH + .19)
    lo = max(0., t[0] - .15)
    if hi < lo:
        raise ValueError("short")
    starts = np.arange(lo, hi+.0126, .025)
    positions = (np.arange(len(STEPS))[:, None] + np.linspace(.07, .93, 7)) * PERIOD
    sample = starts[:, None, None] + positions
    values = np.stack([np.interp(sample, t, x) for x in screen.T], axis=-1)
    black = np.median(values[:, _BLACK, 2:5], axis=(1, 2))
    values -= black[:, None, None, :]
    scale = np.maximum(values[:, :, 3].max(axis=1), 32.)
    diff = values / scale[:, None, None, :] - _REFERENCE[None, :, None, :]
    scores = np.mean(np.minimum(np.abs(diff), .65), axis=(1, 2, 3))
    best = int(scores.argmin())
    if scores[best] > .22:
        raise ValueError("sequence")

    # Refine against observed jump midpoints, not a nominal frame number.
    midpoints = (t[1:] + t[:-1]) * .5
    weights = np.max(np.abs(np.diff(screen, axis=0)), axis=1)
    candidates = []
    for boundary in PERIOD * np.arange(1, len(STEPS)):
        residual = midpoints - (starts[best] + boundary)
        ids = np.flatnonzero(np.abs(residual) <= .29)
        if len(ids):
            j = ids[weights[ids].argmax()]
            if weights[j] >= 8:
                candidates.append(midpoints[j] - boundary)
    if len(candidates) < 11:
        raise ValueError("sequence")
    return float(np.clip(np.median(candidates), lo, hi))


def _centres(t, signals, start):
    # Wait for the LEDs and camera to settle. Exclude both transitions.
    med = np.zeros((len(STEPS), 2, 3))
    jitter = np.zeros((len(STEPS), 2))
    good = np.ones(len(STEPS), dtype=bool)
    for i in range(len(STEPS)):
        offset = start + i*PERIOD
        left, right = np.searchsorted(t, [offset+.48, offset+1.04])
        if right-left < 3 or t[right-1] - t[left] < .18:
            good[i] = False
        if right > left:
            x = signals[left:right]
            med[i] = np.median(x, axis=0)
            # Ignore a single outlier, but catch alternating exposure or
            # motion even with an odd number of samples and a stable median.
            residual = np.max(np.abs(x - med[i]), axis=2)
            jitter[i] = np.quantile(residual, .75, axis=0, method="lower")
    if not good[_BLACK + _GRAY].all() or np.count_nonzero(~good) > 3:
        raise ValueError("short")
    # Interpolate the background on both regions between dark reference steps.
    alpha = np.clip((np.arange(len(STEPS)) - 1) / (len(STEPS)-2), 0., 1.)[:, None, None]
    dark = med[_BLACK]
    background = (1-alpha)*dark[:2].mean(axis=0) + alpha*dark[-1]
    signal = np.maximum(med - background, 0.)
    unstable = (jitter > np.maximum(4., signal.max(axis=2)*.12)).any(axis=1)
    if unstable[_BLACK + _GRAY].sum() > 1 or unstable.sum() > 5:
        raise ValueError("quality")
    return med, signal, good & ~unstable


def _validate_series(signal, good):
    screen, wall = signal[:, 0], signal[:, 1]
    wheel = good[_WHEEL]
    if wheel.sum() < 8:
        raise ValueError("quality")
    s, w = screen[_WHEEL][wheel], wall[_WHEEL][wheel]
    ref = _REFERENCE[_WHEEL][wheel]
    scale = s.max(axis=0)
    if scale.min() < 35:
        raise ValueError("sequence")
    # Check the level ramp and angular order of the 12 saturated patches.
    # Camera gamma changes spacing, but should not reverse the wheel.
    gray = screen[_GRAY].mean(axis=1)
    if (gray.min() < 12 or screen[3].mean() >= gray[1]*.82
            or screen[5].mean() < gray[1]*1.08):
        raise ValueError("sequence")
    # Two patches of the same display can differ slightly in illumination.
    # Compare absolute responses only for this ROI sanity check.
    near = np.max(np.abs(w-s), axis=1) <= 2. + .05 * s.max(axis=1)
    if near.mean() >= .8:
        raise ValueError("wall")
    s = s / scale
    if np.ptp(s, axis=1).min() < .25:
        raise ValueError("sequence")
    red, green, blue = s.T
    hue = np.arctan2(np.sqrt(3.) * (green-blue), 2*red - green - blue)
    expected = np.arange(12)[wheel] * (np.pi / 6)
    phase = np.angle(np.exp(1j*(hue-expected)))
    if (np.max(np.abs(phase)) > np.deg2rad(25)
            or np.any(np.diff(np.unwrap(hue)) <= 0)
            or np.abs(s - ref).mean() > .2):
        raise ValueError("sequence")

    # Reflection should track each channel of the known sweep. A dark wall
    # is normal, a flat signal, unrelated patch or exchanged channels are not.
    if (w.max() < 14 or np.ptp(w, axis=0).min() < 5
            or np.median(w.max(axis=1) / screen[_WHEEL][wheel].max(axis=1)) > 1.35):
        raise ValueError("wall")
    x, y = ref-ref.mean(axis=0), w-w.mean(axis=0)
    corr = (x*y).sum(axis=0) / np.maximum(.001, np.linalg.norm(x, axis=0)*np.linalg.norm(y, axis=0))
    if corr.min() < .4 or corr.mean() < .72:
        raise ValueError("wall")


def _check_exposure(med, signal):
    # The same gray appears three times. Compare level and color across the
    # series, rather than imposing a fixed screen-to-wall brightness ratio.
    gray = signal[_GRAY]
    levels = gray.mean(axis=2)
    if levels[:, 1].min() < 5:
        raise ValueError("wall")
    drift = (np.ptp(levels, axis=0) / np.maximum(1., np.median(levels, axis=0))).max()
    tone = np.ptp(gray / np.maximum(1., gray.sum(axis=2, keepdims=True)), axis=0).max()
    ambient = (np.ptp(med[_BLACK], axis=0) / np.maximum(20., signal.max(axis=0))).max()
    if drift > .48 or tone > .14 or ambient > .32:
        raise ValueError("quality")
    return drift > .17 or tone > .055 or ambient > .10


def _suggest(key, trim, unit_screen, unit_wall):
    # calibration.correct adds one percent of the raw patch peak per point.
    # Apply half a step at most and keep the sum of adjustments nonpositive.
    change = 48 * (unit_screen - unit_wall) / unit_wall.max()
    limited = np.max(np.abs(change)) > 10.
    change = np.rint(change / max(1., np.max(np.abs(change))/10.)).astype(int)
    old = np.asarray(trim)
    nominal = np.asarray(ANCHORS[key], float)
    floor = -np.maximum(0, np.floor(100 * nominal / nominal.max() + old)).astype(int)
    allowed = np.maximum(-100-old, floor)
    update = np.clip(change, allowed, 100-old)
    limited = limited or np.any(update != change)
    # Rounding, an empty channel or a profile boundary can remove a decrease.
    # Do not spend that missing decrease on a different channel.
    while update.sum() > 0:
        update[update.argmax()] -= 1
    return (old + update).tolist(), bool(limited)


def fit_video(t, screen, wall, profile):
    """Fit a draft to two RGB ROI means. All input data and settings are read-only."""
    t, screen, wall = _inputs(t, screen, wall)
    start = _find_start(t, screen)
    if np.array_equal(screen, wall):
        raise ValueError("wall")
    med, signal, good = _centres(t, np.stack((screen, wall), axis=1), start)
    clipped = (((med[:, 0] >= 253) & (_REFERENCE < 1)).any(axis=1)
               | (med[:, 1].max(axis=1) >= 253))
    _validate_series(signal, good & ~clipped)
    warnings = set()
    if _check_exposure(med, signal):
        warnings.add("exposure")
    draft = normalize(profile)
    rows = []
    usable_errors = []
    for i, key in enumerate(ANCHORS, 3):
        s, w = signal[i]
        # A full-scale screen component is expected on a primary. Clipping
        # of its other components or of the wall makes the ratio unreliable.
        unsafe = None
        if not good[i]:
            unsafe = "unstable"
        elif clipped[i]:
            unsafe = "clipped"
        elif s.max() < 12 or w.max() < 9:
            unsafe = "dim"
        su = s / max(1., s.sum())
        wu = w / max(1., w.sum())
        error = float(50 * np.abs(su - wu).sum())
        adjusted = False
        if unsafe:
            warnings.add(unsafe)
        else:
            usable_errors.append(error)
            if error >= 1.:
                values, limited = _suggest(key, draft[key], su, wu)
                if limited:
                    warnings.add("limit")
                adjusted = values != draft[key]
                draft[key] = values
        rows.append(dict(key=key, screen=np.rint(s).astype(int).tolist(),
                         wall=np.rint(w).astype(int).tolist(),
                         error=round(error, 3), adjusted=adjusted, usable=unsafe is None))
    if len(usable_errors) < 10:
        raise ValueError("quality")
    return dict(draft=draft, error=round(float(np.mean(usable_errors)), 3),
                start=round(start, 4), rows=rows, warnings=sorted(warnings))
