"""Studio's engine-to-device boundary. Deliberately never opens hardware."""
import json
import time
import numpy as np
import pytest

from ambiluz.demo import DemoConfig, DemoEngine
from ambiluz.metrics import LiveMetrics
from ambiluz.blink import replay_file


@pytest.fixture
def unit():
    cfg = DemoConfig()
    cfg.data.update(brightness=87,brightness_limit=100,wb_r=100,wb_g=82,wb_b=25,
                    reverse=True,offset=0, color_order="RGB",sync_region="auto",
                    sync_smooth=10,sync_smooth_enabled=True,sync_protection=True,
                    capture_aspect="auto", fps=30)
    engine = DemoEngine(cfg)
    writes = []
    engine.dev._write_all = writes.append
    engine._frame(1.,1.)
    return engine, writes


def test_layout_preview_is_one_led_on_the_actual_wire(unit):
    e, writes = unit
    assert e.preview_zone("perim3", [21,51,21], True, 0, "GRB", [0], (255,0,0))
    e._frame(1.1,1/30)
    assert writes[-1] == b"Ada\x00\x00\x5d" + bytes(92*3) + bytes([0,64,0])
    assert e.preview_zone("perim3",[21,51,21],False,2,"BRG",[2],(0,0,255))
    e._frame(1.2,1/30)
    assert writes[-1][6:] == bytes([64,0,0])+bytes(92*3)
    assert not e.preview_zone("perim3", [21,53,21], False,0,"RGB",[0])
    assert not e.preview_zone("perim3", [21,51,21], False,0,"RGB",[-1])
    e.end_zone_preview()
    e._frame(1.3,1/30)
    assert len(writes[-1]) == 285 and sum(writes[-1][6:]) > 64


def test_pause_never_persists_or_replays_a_zone(unit):
    e,writes = unit
    assert e.preview_zone("perim3",[21,51,21],True,0,"RGB",[40])
    e.set_paused(True)
    assert e._zone_preview is None and not e.preview_zone("perim3",[21,51,21],True,0,"RGB",[40])
    e._frame(2.,1.)
    assert e.cfg["power"] and e.cfg["mode"]=="sync"
    assert e.capture.state=="idle" and not any(writes[-1][6:])
    e.set_paused(False)
    e._frame(3.,1.)
    assert e.capture.state=="running" and any(writes[-1][6:])
    assert e.preview_zone("perim3",[21,51,21],True,0,"RGB",[40])
    e.locked=True
    e._frame(4.,1.)
    assert e._zone_preview is None and not any(writes[-1][6:])


def test_limit_after_calibration_and_during_single_zone(unit):
    e,writes = unit
    e.cfg.set("brightness_limit",10)
    e.cfg.set("wb_r",200)
    for n in range(1,6):
        e._frame(1+n/30,1/30)
        assert max(writes[-1][6:]) <= 25
    e.cfg.set("brightness_limit",4)
    assert e.preview_zone("perim3",[21,51,21],True,0,"RGB",[2])
    e._frame(1.55,1/30)
    assert max(writes[-1][6:]) <= 10


def test_zone_change_counts_and_age():
    m=LiveMetrics()
    now=time.perf_counter()
    m.observe(1,now-.008,now,bytes(9),1/30,30)
    m.observe(1,now-.008,now,bytes(9),1/30,30)
    m.observe(4,now-.002,now,bytes(6)+b"\x02\x00\x00",.12,30)
    s=m.snapshot()
    assert (s["dropped"],s["duplicates"],s["overruns"])==(2,1,1)
    assert s["changed"] == [3] and s["p50_ms"] == 5. and s["p95_ms"] == 7.7
    m.reset()
    assert m.snapshot()["p50_ms"] is None and not m.snapshot()["changed"]


def test_blink_packet_exact_and_in_memory_replay(unit,tmp_path):
    e,writes=unit
    e.cfg.set("brightness_limit",35)
    for n in range(1,88):
        e._frame(1.+n/30.,1/30)
    f=e.blink.save(tmp_path)
    trace=json.loads(f.read_text())
    assert all(r["simulated"] for r in trace["frames"])
    assert bytes.fromhex(trace["frames"][-1]["packet"])==writes[-1]
    assert trace["frames"][-1]["submit_ms"] is not None
    assert trace["settings"]["brightness_limit"]==35
    assert replay_file(f)["different"]==0


def test_fixed_aspect_never_crops_a_second_time(unit):
    e,writes=unit
    e.cfg.set("capture_aspect","16:9")
    e.cfg.set("sync_blackborder",True)
    panel = np.zeros((66,160,3), np.uint8)
    panel[:,27:133] = 120
    e.capture.timed_snapshot=lambda:(panel, e._tick_time, True, 0, time.perf_counter())
    for n in range(32):
        e._frame(2+n/30,1/30)
    assert e.border_crop == (0,66,0,160,66,160)
    assert e.active_sync_region=="full"
