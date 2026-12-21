"""Synthetic two-ROI time series only. No camera, decoder, files, or serial link."""

import json

import numpy as np
import pytest

from ambiluz import calibration as cal
from ambiluz.video_fit import ANCHORS, PERIOD, STEPS, fit_video


def clip(start=1.83, tail=2.1, rate=10, delay=.21, tint=(1., .77, .56), profile=None,
         jitter=True, noise=.45, camera_power=1., seed=201):
    rng = np.random.default_rng(seed)
    t = np.arange(0., start + len(STEPS)*PERIOD + tail, 1/rate)
    if jitter:
        t[1:] += rng.uniform(-.2, .2, len(t)-1) / rate
    series = np.array([ANCHORS.get(key, (0, 0, 0)) for key in STEPS], float)

    def render(lag):
        index = np.floor((t - start - lag) / PERIOD + 1.e-8).astype(int)
        frame = series[np.clip(index, 0, len(STEPS)-1)]
        outside = (index < 0) | (index >= len(STEPS))
        frame[outside] = rng.uniform(10, 100, (outside.sum(), 3))
        return frame

    def camera(rgb, ambient):
        exposed = 255 * np.power(np.clip(rgb / 255, 0, 1), camera_power)
        return np.clip(exposed + ambient + rng.normal(0, noise, rgb.shape), 0, 255)

    source = render(0)
    raw = render(delay)
    light = cal.correct(raw, .72*raw, cal.table(profile))
    return (t, camera(source * .78, [9., 3., 4.]),
            camera(light * .61 * tint, [22., 8., 14.]))


def step(t, key, start=1.83):
    index = 3 + list(ANCHORS).index(key)
    return ((t-start)/PERIOD >= index) & ((t-start)/PERIOD < index+1)


@pytest.mark.parametrize("rate", [8, 10, 12])
@pytest.mark.parametrize("start,tail", [(0., 0.), (2.317, 6.4), (29.964, 30.)])
def test_signature_with_variable_frame_rate_and_padding(rate, start, tail):
    assert STEPS == ("black", "gray", "black", *ANCHORS, "gray", "black")
    assert len(STEPS)*PERIOD == 24.
    frames = clip(rate=rate, start=start, tail=tail)
    saved = [arr.copy() for arr in frames]
    result = fit_video(*frames, {})
    assert abs(result["start"]-start) < .1
    assert list(result["draft"]) == list(ANCHORS)
    assert [row["key"] for row in result["rows"]] == list(ANCHORS)
    assert 0 < result["error"] < 30
    assert json.loads(json.dumps(result, allow_nan=False)) == result
    for x, old in zip(frames, saved):
        np.testing.assert_array_equal(x, old)


@pytest.mark.parametrize("tint", [(1., .77, .56), (.64, .8, 1.), (.78, 1., .7)])
def test_calibration_reduces_error_on_another_recording(tint):
    old = cal.normalize({"yellow": [1, -2, 0], "gray": [2, 1, -2]})
    snapshot = cal.normalize(old)
    before = fit_video(*clip(tint=tint, profile=old), old)
    assert old == snapshot and before["draft"] is not old
    new = before["draft"]
    assert any(row["adjusted"] for row in before["rows"])
    assert all(type(row["usable"]) is bool for row in before["rows"])
    for key, triplet in new.items():
        assert sum(triplet) <= sum(old[key])
        assert max(abs(a-b) for a, b in zip(triplet, old[key])) <= 10
        assert all(type(v) is int and -100 <= v <= 100 for v in triplet)
    after = fit_video(*clip(start=5.364, rate=8, tint=tint, profile=new, seed=314), new)
    assert after["error"] < .85 * before["error"]


def test_ambient_subtraction_ignores_overall_brightness():
    inputs = clip(tint=(1., 1., 1.), noise=0.)
    result = fit_video(*inputs, {})
    assert result["draft"] == cal.normalize({})
    assert result["error"] < .01
    gray = result["rows"][1]
    assert gray["screen"] == [100]*3
    assert gray["wall"] == [56]*3
    assert not any(row["adjusted"] for row in result["rows"])


@pytest.mark.parametrize("power", [.8, 1.15])
def test_mild_camera_gamma_and_delay(power):
    result = fit_video(*clip(camera_power=power, delay=.34), {})
    assert result["draft"]["gray"][0] < 0 < result["draft"]["gray"][2]


def test_profile_limits_and_non_calibration_fields():
    old = {"gray": [-100, 100, 100], "red": [99, -99, 90], "brightness": 12, "wb_b": 80}
    result = fit_video(*clip(), old)
    assert all(-100 <= v <= 100 for values in result["draft"].values() for v in values)
    assert set(result["draft"]) == set(ANCHORS)
    assert "limit" in result["warnings"]


def test_noisy_clipped_dim_and_missing_anchors_are_skipped():
    t, screen, wall = clip()
    wall[step(t, "lime"), 1] = 255
    wall[step(t, "shadows")] = [23, 9, 15]
    noise = np.flatnonzero(step(t, "azure"))
    wall[noise] += np.where((noise % 2)[:, None] == 0, [65, 0, 0], [0, 55, 0])
    keep = ~step(t, "rose")
    old = cal.normalize({key: [3, -2, 1] for key in ("shadows", "lime", "rose", "azure")})
    result = fit_video(t[keep], screen[keep], wall[keep], old)
    assert {"clipped", "dim", "unstable"} <= set(result["warnings"])
    for row in result["rows"]:
        if row["key"] in ("shadows", "lime", "rose", "azure"):
            assert not row["adjusted"] and not row["usable"]
            assert result["draft"][row["key"]] == old[row["key"]]


def test_substantial_exposure_change_warns_or_rejects():
    t, screen, wall = clip()
    gray_end = (t >= 1.83+18*PERIOD) & (t < 1.83+19*PERIOD)
    screen[gray_end] *= .76
    assert "exposure" in fit_video(t, screen, wall, {})["warnings"]
    screen[gray_end] *= .45
    with pytest.raises(ValueError, match="^quality$"):
        fit_video(t, screen, wall, {})


@pytest.mark.parametrize("wrong", ["random", "shuffle", "swap", "unrelated", "dark", "same",
                                  "grayscale", "inverted", "overexposed", "shaking"])
def test_wrong_clip_and_wrong_roi_rejected(wrong):
    t, screen, wall = clip()
    rng = np.random.default_rng(41)
    if wrong == "random":
        screen[:] = rng.uniform(20, 220, screen.shape)
    elif wrong == "shuffle":
        for i in range(3,18):
            screen[(t >= 1.83+i*PERIOD) & (t < 1.83+(i+1)*PERIOD)] = list(ANCHORS.values())[17-i]
    elif wrong == "swap":
        screen[step(t, "orange")] = [200, 200, 4]
        screen[step(t, "yellow")] = [200, 100, 4]
    elif wrong == "unrelated":
        wall[:] = np.roll(wall, 41, axis=0)
    elif wrong == "dark":
        wall.fill(12)
    elif wrong == "same":
        wall[:] = screen
    elif wrong == "grayscale":
        wall[:] = wall.mean(axis=1, keepdims=True)
    elif wrong == "inverted":
        screen, wall = wall, screen
    elif wrong == "overexposed":
        wall[:] = np.minimum(wall * 9, 255)
    elif wrong == "shaking":
        wall[:] = np.clip(wall + rng.normal(0, 35, wall.shape), 0, 255)
    with pytest.raises(ValueError, match="^(sequence|wall|quality)$"):
        fit_video(t, screen, wall, {})


def test_bad_shape_time_range_and_short_video():
    t, s, w = clip()
    for inputs in [(t, s[:, 2], w), (t[:-1], s, w), (t[::-1], s, w),
                   (t, s + np.nan, w), (t, s, w + 255), (t * 0, s, w)]:
        with pytest.raises(ValueError, match="^invalid$"):
            fit_video(*inputs, {})
    with pytest.raises(ValueError, match="^short$"):
        fit_video(t[:210], s[:210], w[:210], {})


@pytest.mark.parametrize("gain", [.98, 1.02])
def test_two_different_spots_on_the_same_display_are_rejected(gain):
    t, screen, _ = clip()
    second = screen * gain + np.random.default_rng(91).normal(0, 1., screen.shape)
    with pytest.raises(ValueError, match="^wall$"):
        fit_video(t, screen, np.clip(second, 0, 255), {})


def test_isolated_clipped_color_not_used_in_mean_or_adjustment():
    t, screen, wall = clip()
    screen[step(t, "red"), 2] = 255.
    result = fit_video(t, screen, wall, {})
    red = next(r for r in result["rows"] if r["key"] == "red")
    assert not red["usable"] and not red["adjusted"]
    good = [r["error"] for r in result["rows"] if r["usable"]]
    assert len(good) >= 13 and result["error"] == pytest.approx(np.mean(good), abs=.001)
