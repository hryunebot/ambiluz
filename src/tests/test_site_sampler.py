"""Offline tests for browser sampling. All window IDs and clocks are synthetic."""
import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ambiluz.site_policy import SiteDelay, decide
from ambiluz.site_sampler import SiteSampler


@pytest.mark.parametrize(("host", "rules", "title", "fallback", "expected"), [
    ("www.rezka.ag", {}, True, True, ("edges", "site")),
    ("old.yummyani.me", {}, False, False, ("anime", "site")),
    ("movie.example", {}, True, True, ("edges", "unknown")),
    ("movie.example", {"movie.example": "anime"}, False, False, ("anime", "site")),
    ("anitube.in.ua", {"anitube.in.ua": "edges"}, True, True, ("edges", "site")),
    (None, {}, True, False, ("edges", "unavailable")),
    (None, {}, True, "yes", ("edges", "unavailable")),
    (None, {}, True, True, ("anime", "title")),
    (None, {}, False, True, ("edges", "title")),
])
def test_explicit_site_outranks_the_optional_title(host, rules, title, fallback, expected):
    assert decide(host, rules, title, fallback) == expected


def test_effect_must_hold_for_400_ms_in_both_directions():
    d = SiteDelay()
    assert d.result == ("edges", "unavailable")
    assert d.update(1., "anime", "site") == ("edges", "pending")
    assert d.update(1., "anime", "site") == ("edges", "pending")
    assert d.update(1.399, "anime", "title") == ("edges", "pending")
    assert d.update(1.400, "anime", "title") == ("anime", "title")
    assert d.update(1.401, "anime", "site") == ("anime", "site")
    assert d.update(1.5, "edges", "unknown") == ("anime", "pending")
    assert d.update(1.89, "edges", "site") == ("anime", "pending")
    assert d.update(1.9, "edges", "unavailable") == ("edges", "unavailable")


@pytest.mark.parametrize("second", [1., 5.])
def test_backward_timestamp_or_long_gap_restarts_observation(second):
    d = SiteDelay()
    d.update(2., "anime", "site")
    assert d.update(second, "anime", "site") == ("edges", "pending")
    assert d.update(second+.399, "anime", "site") == ("edges", "pending")
    assert d.update(second+.4, "anime", "site") == ("anime", "site")


def test_brief_detour_and_invalid_choices_do_not_select_anime():
    d = SiteDelay()
    d.update(0., "anime", "site")
    assert d.update(.30, "edges", "unknown") == ("edges", "unknown")
    assert d.update(.41, "anime", "site") == ("edges", "pending")
    assert d.update(.81, "anime", "bad") == ("edges", "unavailable")
    assert d.update(1.3, "bad", "site") == ("edges", "unavailable")


class Settings(dict):
    version = 0

    def __init__(self):
        super().__init__(sync_sampling="auto", site_rules={"page.example":"anime"},
                         anime_keywords="synthetic", title_fallback=False)


@pytest.fixture
def probe(monkeypatch):
    # Never import a native browser backend, even when exercising a real worker.
    reader = Mock(return_value=("anime", "site"))
    monkeypatch.setitem(sys.modules, "ambiluz.opera_address", SimpleNamespace(read_choice=reader))
    cfg = Settings()
    s = SiteSampler()
    enabled = Mock(return_value=True)

    def poll(now, hwnd=111):
        return s.poll(hwnd, now, cfg, enabled)

    return SimpleNamespace(s=s, cfg=cfg, enabled=enabled, reader=reader, poll=poll)


@pytest.fixture
def step(probe, monkeypatch):
    jobs = []
    monkeypatch.setattr(probe.s, "_submit", jobs.append)

    def complete():
        assert len(jobs) == 1
        token, stamp, operation = jobs.pop()
        probe.s.results.put((token, stamp, operation()))

    probe.jobs = jobs
    probe.complete = complete
    return probe


def test_sample_cadence_and_reset(step):
    assert step.poll(0.) == (False, "unavailable")
    step.complete()
    assert step.poll(.01) == (False, "pending")
    assert step.poll(.199) == (False, "pending") and not step.jobs
    assert step.poll(.20) == (False, "pending")
    step.complete()
    assert step.poll(.21) == (False, "pending")
    assert step.poll(.40) == (False, "pending")
    step.complete()
    assert step.poll(.41) == (True, "site")
    assert step.reader.call_count == 3
    assert step.reader.call_args.args[:4] == (111, {"page.example":"anime"}, "synthetic", False)
    permitted = step.reader.call_args.args[4]
    assert permitted()
    step.s.reset()
    assert not step.s.active and not permitted()
    assert step.poll(.42) == (False, "unavailable")
    step.complete()
    assert step.poll(.43) == (False, "pending")


def test_missing_hwnd_never_submits_and_reverts_after_dwell(step):
    for t in (0., .2, .4):
        step.poll(t)
        step.complete()
    assert step.poll(.41) == (True, "site")
    assert step.poll(.45, None) == (True, "pending")
    assert step.poll(.84, None) == (True, "pending")
    assert step.poll(.85, None) == (False, "unavailable")
    assert not step.jobs and step.reader.call_count == 3


@pytest.mark.parametrize("change", ["window", "version", "reset", "disabled", "manual"])
def test_revoked_job_never_starts_a_read(step, change):
    step.poll(10.)
    if change == "window":
        step.poll(10.01, 222)
    elif change == "version":
        step.cfg.version += 1
    elif change == "reset":
        step.s.reset()
    elif change == "disabled":
        step.enabled.return_value = False
    else:
        step.cfg["sync_sampling"] = "edges"
    step.complete()
    step.reader.assert_not_called()


@pytest.mark.parametrize("change", ["window", "version", "reset", "old", "future"])
def test_completed_probe_cannot_cross_generation_or_age_limit(step, change):
    step.poll(10.)
    step.complete()
    stamp, hwnd = 10.01, 111
    if change == "window":
        hwnd = 222
    elif change == "version":
        step.cfg.version += 1
    elif change == "reset":
        step.s.reset()
    elif change == "old":
        stamp = 10. + SiteSampler.MAX_AGE + .01
    else:
        stamp = 9.99
    assert step.poll(stamp, hwnd) == (False, "unavailable")
    assert step.s.delay.pending is None


def test_slow_probe_expires_previously_selected_mode(step):
    for t in (0., .2, .4):
        step.poll(t)
        step.complete()
    assert step.poll(.41) == (True, "site")
    step.poll(.6)
    assert step.poll(1.5) == (False, "unavailable")
    step.complete()
    assert step.poll(1.7) == (False, "unavailable")
    assert len(step.jobs) == 1


def test_reader_options_are_explicit_and_current(step):
    step.cfg.update(anime_keywords="chosen words", title_fallback=True)
    step.poll(1.)
    step.complete()
    args = step.reader.call_args.args
    assert args[:4] == (111, step.cfg["site_rules"], "chosen words", True)
    step.cfg.version += 1
    assert not args[4]()
    step.cfg.update(title_fallback=1)
    step.poll(1.01)
    step.complete()
    assert step.reader.call_args.args[3] is False


def test_worker_creation_failure_is_recoverable(probe, monkeypatch):
    monkeypatch.setattr(probe.s, "_submit", Mock(side_effect=RuntimeError("test")))
    assert probe.poll(1.) == (False, "unavailable")
    assert not probe.s.busy and not probe.s.active
    probe.reader.assert_not_called()


def test_stalled_reader_does_not_block_capture_or_queue_more_work(probe):
    entered, release, timed_out = threading.Event(), threading.Event(), threading.Event()

    def blocked(hwnd, rules, words, fallback, permitted):
        entered.set()
        if not release.wait(3):
            timed_out.set()
        return "anime", "site"

    probe.reader.side_effect = blocked
    try:
        assert probe.poll(0.) == (False, "unavailable")
        assert entered.wait(2)
        permit = probe.reader.call_args.args[4]
        assert permit()
        original_queue = probe.s.jobs
        for i in range(1, 81):
            if i == 10:
                probe.s.reset()
                assert not permit()
            assert probe.poll(i/30, 111 if i < 10 else 222) == (False, "unavailable")
        assert probe.s.jobs is original_queue and original_queue.empty()
        assert probe.reader.call_count == 1
        assert not timed_out.is_set()
        release.set()
        # Deterministic hand-off: wait in the test, never in poll().
        result = probe.s.results.get(timeout=2)
        probe.s.results.put(result)
        assert probe.poll(2.8, None) == (False, "unavailable")
        assert not probe.s.busy
    finally:
        release.set()
        if probe.s.jobs is not None:
            probe.s.jobs.put(None)


def test_reader_error_is_unavailable_and_worker_recovers(probe):
    probe.reader.side_effect = [OSError("synthetic"), ("anime", "site")]
    try:
        for t, expected in [(0., (False, "unavailable")), (.2, (False, "pending"))]:
            probe.poll(t)
            result = probe.s.results.get(timeout=2)
            probe.s.results.put(result)
            assert probe.poll(t+.01) == expected
        assert probe.reader.call_count == 2
    finally:
        if probe.s.jobs is not None:
            probe.s.jobs.put(None)


@pytest.mark.parametrize("change", ["window", "profile"])
def test_restart_dwell_on_identity_change(step, change):
    step.poll(0)
    step.complete()
    assert step.poll(.01) == (False, "pending")
    if change == "profile":
        step.cfg.version += 1
    hwnd = 222 if change == "window" else 111
    step.poll(.60, hwnd)
    step.complete()
    assert step.poll(.61, hwnd) == (False, "pending")
    step.poll(1., hwnd)
    step.complete()
    assert step.poll(1.01, hwnd) == (True, "site")


def test_freshness_is_bounded_from_probe_start(step):
    step.poll(0.)
    step.complete()
    step.poll(.99)
    step.complete()
    assert step.poll(1.98) == (True,"site")
    assert step.poll(2.00) == (False,"unavailable")


def test_fallback_disabled_during_inflight_title(step):
    step.cfg.update(title_fallback=True)
    step.poll(0.)
    step.cfg.version += 1
    step.cfg.update(title_fallback=False)
    step.complete()
    step.reader.assert_not_called()
    step.poll(.4)
    step.complete()
    assert step.reader.call_args.args[3] is False


def test_reenter_auto_does_not_replay_published_choice(step):
    for t in [0.,.2,.4]:
        step.poll(t)
        step.complete()
    assert step.poll(.41) == (True, "site")
    step.s.reset()
    step.cfg.version += 2
    assert step.poll(.45) == (False, "unavailable")
    step.complete()
    assert step.poll(.46) == (False, "pending")
