"""Synthetic spatial sampling only. No screen, capture, or device is needed."""

import numpy as np
import pytest

from ambiluz.anime import sample_anime
from ambiluz.layout import Layout, LEFT, TOP, RIGHT, BOTTOM
from ambiluz.sampling import sample_rectangles


def sample(frame, layout, bounds=None, depth=.12, reach=.34):
    if bounds is None:
        bounds = (0, 0, frame.shape[1], frame.shape[0])
    result = sample_anime(frame, layout, bounds, depth, reach)
    assert result.shape == (layout.n, 3) and result.dtype == np.float32
    assert np.isfinite(result).all() and result.min() >= 0 and result.max() <= 255
    return result


@pytest.mark.parametrize("kind,counts", [
    ("perim3", [21, 51, 21]), ("perim4", [5, 7, 3, 9]),
    ("perim4", [0, 0, 0, 9]), ("sides2", [0, 19]), ("sides2", [4, 17]),
    ("strip", [29, 29]), ("perim4", [300]*4),
])
@pytest.mark.parametrize("color", [(0, 0, 0), (255, 255, 255), (255, 222, 13), (4, 10, 34)])
def test_constant_fields_and_tiny_crops(kind, counts, color):
    layout = Layout(kind, counts, reverse=True, offset=3)
    frame = np.full((66, 160, 3), color, np.uint8)
    frame.flags.writeable = False
    for bounds in [None, (15.375, 1.5, 121.95, 61.125), (23.15, 6.18, 23.6, 6.94)]:
        got = sample(frame, layout, bounds)
        np.testing.assert_allclose(got, np.broadcast_to(color, got.shape), atol=1.e-4)


def test_stationary_rim_tracks_the_inner_band_immediately():
    layout = Layout("sides2", [21, 21])
    bg = np.array([15, 23, 41])
    frame = np.full((66, 100, 3), bg, np.uint8)
    before = sample(frame, layout)
    for changing in [(225, 43, 16), (12, 47, 200), (0, 0, 0), bg]:
        frame[:, 12:34] = changing
        actual = sample(frame, layout)
        expected = before.copy()
        expected[:21] = .6*bg + .4*np.array(changing)
        np.testing.assert_allclose(actual, expected, atol=.0001)
        np.testing.assert_array_equal(actual[21:], before[21:])


def test_spatial_weight_decays_continuously_to_zero_at_reach():
    layout = Layout("sides2", [1, 1])
    frame = np.zeros((9, 100, 3), np.uint8)
    influence = []
    for x in range(50):
        frame[:, x, 0] = 200
        influence.append(sample(frame, layout)[0, 0] / 200.)
        frame[:, x, 0] = 0
    assert np.diff(influence).max() <= 1.e-6
    assert sum(influence[:12]) == pytest.approx(.60, abs=.0001)
    assert sum(influence[12:34]) == pytest.approx(.40, abs=.0001)
    assert max(influence[34:]) < 1.e-7 and 0 < influence[33] < .001
    assert abs(influence[11] - influence[12]) < .001


@pytest.mark.parametrize("reach", [.20, .34, .45])
def test_screen_center_never_leaks_into_any_side(reach):
    layout = Layout("perim4", [11, 15, 14, 9], True, 12)
    frame = np.zeros((100, 100, 3), np.uint8)
    gap = round(reach * 100)
    frame[gap:100-gap, gap:100-gap] = (255, 255, 255)
    assert sample(frame, layout, reach=reach).max() < .001


@pytest.mark.parametrize("side,ys,xs,index", [
    (LEFT, slice(40, 50), slice(14, 28), 5),
    (TOP, slice(14, 28), slice(40, 50), 14),
    (RIGHT, slice(40, 50), slice(72, 86), 24),
    (BOTTOM, slice(72, 86), slice(40, 50), 35),
])
def test_same_logical_zone_only_even_with_offset_and_reversal(side, ys, xs, index):
    frame = np.zeros((100, 100, 3), np.uint8)
    frame[ys, xs] = (0, 222, 80)
    for reverse, offset in ((True, 13), (False, 0)):
        layout = Layout("perim4", [10]*4, reverse=reverse, offset=offset)
        got = sample(frame, layout)
        assert layout.side[index] == side and got[index, 1] > 50
        assert np.flatnonzero(got.max(axis=1) > .01).tolist() == [index]


def test_fractional_bounds_and_no_bars_or_mutation():
    layout = Layout("perim4", [7, 13, 7, 13], reverse=True, offset=-4)
    frame = np.full((66, 160, 3), [255, 200, 12], np.uint8)
    frame[11:59, 35:125] = (40, 31, 97)
    old = frame.copy()
    got = sample(frame, layout, (35.4, 11.375, 124.702, 58.5))
    np.testing.assert_allclose(got, np.full_like(got, [40, 31, 97]), atol=.0001)
    np.testing.assert_array_equal(old, frame)


def test_exact_fractional_zone_area_with_no_extra_band():
    frame = np.random.default_rng(17).integers(0, 130, (66, 160, 3), np.uint8)
    layout = Layout("perim4", [17, 31, 17, 31])
    x0, y0, x1, y1 = bounds = (10.25, 5.6, 128.91, 63.75)
    scale = (x1-x0, y1-y0)*2
    rects = layout.rects(.25) * scale + (x0, y0)*2
    np.testing.assert_allclose(sample(frame, layout, bounds, .25, .25),
                               sample_rectangles(frame, rects), atol=.0003)


@pytest.mark.parametrize("color", [(255, 255, 255), (255, 222, 12), (209, 213, 216)])
@pytest.mark.parametrize("row", [1, 13, 46, 62])
def test_subtitle_and_hud_in_outer_and_inner_zones(color, row):
    layout = Layout("perim4", [21, 51, 21, 51])
    frame = np.full((66, 160, 3), [12, 23, 54], np.uint8)
    baseline = sample(frame, layout)
    frame[row:row+3, 11:149] = color
    frame[24:37, 2:5] = color
    frame[30:38, 112:114] = color
    actual = sample(frame, layout)
    assert np.abs(actual - baseline).max() < 6
    # The text is genuinely visible to conventional outer sampling.
    assert sample_rectangles(frame, layout.rects(.12) * (160, 66, 160, 66)).max() > 65


def test_real_white_region_and_dark_cut_are_immediate():
    layout = Layout("perim4", [10]*4)
    frame = np.zeros((100, 100, 3), np.uint8)
    frame[:, :50] = 255
    got = sample(frame, layout)
    assert got[:10].min() == 255 and not got[20:30].any()
    frame.fill(0)
    assert not sample(frame, layout).any()
    frame.fill(255)
    assert sample(frame, layout).min() == 255


@pytest.mark.parametrize("bounds", [(1, 2, 1, 8), (-1, 0, 13, 9), (0, 0, 14, 11)])
def test_invalid_bounds_fail_explicitly(bounds):
    with pytest.raises(ValueError):
        sample(np.zeros((10, 14, 3), np.uint8), Layout("strip", [3]), bounds)
