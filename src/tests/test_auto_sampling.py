"""No native calls. Exercise consent, published-frame coherence and routing."""
from types import SimpleNamespace
from unittest.mock import Mock
import json
import numpy as np
from ambiluz import browser_hint, capture
from ambiluz.config import Config
from ambiluz.engine import Engine
from ambiluz.device import SerialDevice


def test_no_title_by_default_and_no_cross_monitor_read(tmp_path, monkeypatch):
    import sys

    cap = capture.ScreenCapture(Config(str(tmp_path / "cfg.json")))
    assert cap.cfg["sync_sampling"] == "edges"
    assert cap.cfg["title_fallback"] is False
    box = (0, 0, 3440, 1440)
    inactive = (False, "unavailable")

    def bounds(hwnd, p):
        p._obj.left = 80
        p._obj.right = 1200
        p._obj.bottom = 1000
        return True

    def complete(job):
        token, stamp, operation = job
        cap._sites.results.put((token, stamp, operation()))

    native = Mock(side_effect=bounds)
    title = Mock(side_effect=AssertionError("Unexpected window title access"))
    reader = Mock(return_value=("anime", "site"))
    monkeypatch.setattr(capture, "_user32", SimpleNamespace(GetWindowRect=native))
    monkeypatch.setattr(browser_hint, "foreground_result", title)
    monkeypatch.setitem(sys.modules, "ambiluz.opera_address", SimpleNamespace(read_choice=reader))
    monkeypatch.setattr(cap._sites, "_submit", complete)

    for mode in ("edges", "anime", "auto"):
        cap.cfg.set("sync_sampling", mode)
        cap.allow_browser_check = mode != "auto"
        assert cap._browser_mode(123, box, 1.) == inactive
    native.assert_not_called()
    cap.allow_browser_check = True
    assert cap._browser_mode(123, (3440, 0, 800, 600), 1.) == inactive
    assert cap._browser_mode(123, (1200, 0, 300, 600), 1.) == inactive
    reader.assert_not_called()

    # Even immediate test results are consumed on the following capture.
    assert cap._browser_mode(123, box, 1.) == inactive
    for stamp in (1.01, 1.19, 1.20, 1.21, 1.39, 1.40):
        assert cap._browser_mode(123, box, stamp) == (False, "pending")
    assert cap._browser_mode(123, box, 1.41) == (True, "site")
    assert reader.call_count == 3
    for call in reader.call_args_list:
        assert call.args[:4] == (123, {}, cap.cfg["anime_keywords"], False)
    cap.cfg.set("sync_sampling", "edges")
    assert cap._browser_mode(123, box, 1.42) == inactive
    assert not cap._sites.active
    assert not reader.call_args.args[4]()
    assert reader.call_count == 3
    title.assert_not_called()


def test_published_hint_and_actual_frames(tmp_path,monkeypatch):
    cfg = Config(str(tmp_path / "config.json"))
    for k,v in dict(sync_sampling="auto", model="SKA134", reverse=True, sync_gamma=10,
                    sync_saturation=100, brightness=87).items():
        cfg.set(k,v)
    e = Engine(cfg, demo=True)
    e.dev = SerialDevice("sim")
    e.dev.model = "SKA134"
    e.dev.wait_until_ready = lambda: None
    e.dev._write_all = lambda p: setattr(e.dev, "packet", p)
    monkeypatch.setattr(e, "_ensure_device", lambda now: True)
    cap = e.capture
    cap._want = True
    cap.state = "running"
    f = np.full((66,160,3), 65, np.uint8)
    f[16:50,20:53] = (255,40,30)
    e._fade = 1.
    def tick(i,hit):
        cap._publish(0,f,(3440,1440),True,23,23,i/30,(23,True),hit)
        assert cap.anime_for(cap.frame_count) == hit
        assert not cap.anime_for(cap.frame_count-1)
        assert e._frame(i/30,1/30) == 93
        assert not cap.allow_browser_check  # mock / demo never inspects the desktop
        return np.frombuffer(e.dev.packet[6:], np.uint8).reshape(-1,3).astype(int)
    for i in range(1,15):
        normal = tick(i,False)
    assert e.active_sampling == "edges"
    for i in range(15,36):
        selected = tick(i,True)
    assert e.active_sampling == "anime"
    assert np.array_equal(selected[:21],normal[:21])
    assert (selected[72:,0]-normal[72:,0]).max() > 30
    cfg.set("sync_sampling","edges")
    for i in range(36,55):
        new = tick(i,True)
    assert e.active_sampling == "edges"
    assert abs(new-normal).max() <= 1
    assert e.dev.short_frames == 0 and e.dev.full_frames == 54
    assert "аниме" not in json.dumps(e.diag, ensure_ascii=False)


def test_malformed_file_stays_manual(tmp_path):
    file = tmp_path / "bad.json"
    file.write_text(json.dumps(dict(sync_sampling="guess", anime_depth=[], anime_keywords=["ani"])))
    c = Config(str(file))
    assert c["sync_sampling"] == "edges" and c["anime_depth"] == 34 and not c["anime_keywords"]


def test_pairing_is_atomic_across_two_frames(tmp_path):
    cap = capture.ScreenCapture(Config(str(tmp_path / "profile.json")))
    cap._want = True
    cap._publish(0, "first", (1,1), True, 1, 1, .1, (1,True), True, "site")
    first = cap.timed_site_snapshot()
    cap._publish(0, "second", (1,1), False, 2, 1, .2, (2,False), False, "unknown")
    assert first == ("first", 1, True, 0, .1, True, "site")
    assert cap.timed_site_snapshot() == ("second", 2, False, 1, .2, False, "unknown")
    assert cap.sampling_for(1) == (False, "unavailable")
