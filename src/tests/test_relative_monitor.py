"""Only synthetic wire bytes are used here, including the measured 157 ms case."""

import numpy as np
import pytest

from ambiluz.edge_monitor import EdgeMonitor
from ambiluz.layout import Layout


def run(levels, *, fps=30, layout=None, idx=None, times=None, grabs=None,
        base=200, watcher=None, edges=()):
    if layout is None:
        layout = Layout("perim3", [21, 51, 21], reverse=True)
    if idx is None:
        idx = np.arange(72, 90)
    watcher = watcher or EdgeMonitor({})
    for i, level in enumerate(levels):
        rgb = np.full((layout.n, 3), base, dtype=np.uint8)
        rgb[idx] = level
        stamp = times[i] if times is not None else i / fps
        watcher.watch(rgb.tobytes(), stamp, layout, i if grabs is None else grabs[i],
                      "full", "test", edges, False)
    return watcher.diag["edge_events"]


@pytest.mark.parametrize("fps", [30, 60])
@pytest.mark.parametrize("returned", [195, 200])
def test_five_tick_partial_dip(fps, returned):
    event, = run([200] + [40] * 5 + [returned, 200, 200], fps=fps)
    assert event["side"] == "left" and event["kind"] == "dip"
    assert event["leds"] == 18 and event["adjacent"]
    assert (event["first"], event["last"], event["delta"]) == (72, 89, 160)
    assert (event["ms"], event["frames"]) == (round(5000 / fps), 5)


@pytest.mark.parametrize("fps", [30, 60])
@pytest.mark.parametrize("returned", [195, 200])
@pytest.mark.parametrize("trough", [0, 5, 40])
def test_157ms_return_is_time_based(fps, returned, trough):
    ticks = [i / fps for i in range(1, 32) if i / fps < .157]
    times = [11 - 1 / fps, 11] + [11 + t for t in ticks] + [11.157]
    event, = run([200] + [trough] * (len(ticks)+1) + [returned], times=times)
    assert (event["ms"], event["frames"]) == (157, 5 if fps == 30 else 10)
    assert event["delta"] == 200 - trough and event["leds"] == 18


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("side,name", [(0, "left"), (1, "upper"), (2, "right"), (3, "bottom")])
def test_neighbor_pairs_use_layout_not_cable_position(reverse, side, name):
    layout = Layout("perim4", [8, 11, 6, 10], reverse=reverse, offset=6)
    logical = np.flatnonzero(layout.side == side)
    idx = np.flatnonzero(np.isin(layout.perm, logical[[0, 1, -1]]))
    event, = run([200, 40, 195], layout=layout, idx=idx)
    assert (event["side"], event["leds"], event["adjacent"]) == (name, 2, True)


def test_pair_can_wrap_across_wire_ends_and_event_has_raw_range():
    layout = Layout("perim4", [5, 7, 5, 7], offset=19)
    edges = [(t, np.full((layout.n, 3), level)) for t, level in [(0., 200), (.03, 40)]]
    event, = run([200, 40, 200], layout=layout, idx=[0, -1], edges=edges)
    assert event["side"] == "bottom" and event["adjacent"] and event["raw_range"] == 160


@pytest.mark.parametrize("idx", [[1], [1, 3], [4, 5], [0, 16]])
@pytest.mark.parametrize("trough", [0, 40])
def test_no_isolated_or_cross_side_relative_alarm(idx, trough):
    layout = Layout("perim3", [5, 7, 5])
    assert not run([200, trough, 200], layout=layout, idx=idx)


@pytest.mark.parametrize("start,low,detect", [
    (48, 24, True), (46, 23, False), (200, 100, True), (200, 101, False),
    (51, 25, True), (51, 26, False), (200, 40, True),
])
def test_both_thresholds_are_inclusive(start, low, detect):
    assert bool(run([start, low, start], base=start)) == detect


@pytest.mark.parametrize("elapsed", [.30999, .310, .31001, .340])
def test_window_from_first_dipped_packet(elapsed):
    times = [0.96, 1., 1.09, 1.19, 1.27, 1. + elapsed]
    result = run([200, 40, 40, 40, 40, 200], times=times)
    assert bool(result) == (elapsed <= .310)


def test_duplicate_capture_ids_do_not_multiply_frame_count():
    event, = run([200, 40, 40, 40, 40, 200], grabs=[4, 5, 5, 6, 6, 7])
    assert (event["frames"], event["ms"]) == (2, 133)


def test_gap_timestamp_reversal_and_layout_change_cancel_pending_event():
    assert not run([200, 40, 200], times=[0., .04, .161])
    assert not run([200, 40, 200], times=[0., .04, .03])
    event, = run([200, 40, 200], times=[0., .04, .16])
    assert event["ms"] == 120
    watcher = EdgeMonitor({})
    run([200, 40], watcher=watcher)
    assert not run([200], watcher=watcher, times=[.065],
                   layout=Layout("perim3", [21, 51, 21], offset=1))


def test_one_event_for_a_ramped_return_not_a_second_for_the_last_step():
    levels = [200, 40, 25, 65, 120, 176, 191, 195, 199, 200]
    event, = run(levels)
    assert event["delta"] == 175 and event["leds"] == 18
    assert len(run(levels + [40, 195, 200])) == 2


def test_no_dip_on_hue_change_partial_recovery_or_long_dark_scene():
    assert not run([(200, 0, 0), (0, 200, 0), (0, 0, 200)])
    assert not run([200, 40, 135, 177, 185, 185])
    assert not run([200] + [40] * 20 + [195, 200], fps=60)


def test_dark_scene_rise_and_dip_still_work_after_more_than_nine_packets():
    for first, middle, kind in [(1, 16, "rise"), (16, 1, "dip")]:
        event, = run([first] + [middle] * 14 + [first], fps=60)
        assert (event["kind"], event["frames"], event["delta"]) == (kind, 14, 15)
