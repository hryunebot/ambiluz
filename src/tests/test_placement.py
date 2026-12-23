"""Synthetic placement tests. Never open a device, desktop or live profile."""
from copy import deepcopy
import json

import numpy as np
import pytest

from ambiluz import models, placement
from ambiluz.anime import sample_anime
from ambiluz.config import Config
from ambiluz.device import SerialDevice
from ambiluz.engine import Engine
from ambiluz.layout import Layout, LEFT, TOP, RIGHT, BOTTOM
from ambiluz.sampling import sample_rectangles


@pytest.fixture
def wire(tmp_path, monkeypatch):
    monkeypatch.setattr(Engine, "_ensure_device", lambda self, now: None)
    monkeypatch.setattr(SerialDevice, "open", lambda *a: pytest.fail("device access"))
    path = tmp_path / "synthetic.json"
    path.write_text('{"config_version":2,"future_field":{"keep":23}}', encoding="utf8")
    cfg = Config(str(path))
    for k,v in dict(model="SKA134", reverse=True, offset=-9, brightness=100,
                    sync_smooth_enabled=False, sync_region="auto", sync_gamma=10,
                    sync_saturation=100, sync_minlevel=0, color_order="RGB").items():
        cfg.set(k,v)
    e = Engine(cfg, demo=True)
    e.capture.state = "running"
    e.capture.screen_size = (1920,1080)
    e.dev = dev = SerialDevice("in-memory")
    dev.model = "SKA134"
    dev.wait_until_ready = lambda: None
    packets = []
    dev._write_all = lambda block: packets.append(bytes(block))
    e._fade = 1.
    e._ensure_layout()

    def tick(frame):
        e.capture.frame = frame
        e.capture.frame_count += 1
        n = e._frame(e.capture.frame_count / 30., 1/30.)
        assert e.dev is dev and not e._force_reconnect
        assert len(packets) == e.capture.frame_count
        assert len(packets[-1]) == 6 + 3*n and n == e.layout.n
        return np.frombuffer(packets[-1],np.uint8,offset=6).reshape(n,3)

    return cfg, e, tick, path


@pytest.mark.parametrize("model", sorted(models.MODELS))
@pytest.mark.parametrize("reverse,offset", [(False,0),(True,-7)])
def test_returning_to_factory_points_reuses_exact_stock_geometry(model, reverse, offset):
    shape = models.lookup(model)
    orig = Layout(*shape, reverse, offset)
    data = placement.points(orig)
    assert data == placement.defaults(orig) and not placement.is_custom(orig)
    restored = Layout(*shape, reverse, offset, placement=data)
    assert not placement.is_custom(restored)
    for field in ("a0","a1","side","perm","pos","upper_right","linked","halves"):
        np.testing.assert_array_equal(getattr(restored,field), getattr(orig,field))
    np.testing.assert_array_equal(restored.rects(.12), orig.rects(.12))
    assert restored.rects(.12).dtype == orig.rects(.12).dtype == np.float32
    data[0][0] = 99
    assert placement.points(orig)[0][0] != 99


def test_reorder_is_physical_not_an_extra_reversal():
    data = [[BOTTOM,.25], [TOP,.97], [LEFT,.75], [TOP,.05], [RIGHT,.25], [LEFT,.21]]
    layout = Layout("perim3", [1,4,1], True, 4, placement=data)
    assert placement.points(layout) == data
    assert placement.defaults(layout) == placement.points(Layout("perim3", [1,4,1], True, 4))
    assert layout.perm.tolist() == [5,3,1,2,4,0]
    assert layout.side.tolist() == [0,0,1,1,2,3]
    np.testing.assert_allclose(layout.pos[layout.perm],
                               [[.75,1],[.97,0],[0,.25],[.05,0],[1,.25],[0,.79]])
    np.testing.assert_array_equal(layout.upper_right[layout.perm], [0,1,0,0,0,0])
    assert layout.halves[0][layout.perm].tolist() == [False,False,True,True,False,True]
    data[1][0] = 3
    assert placement.points(layout)[1] == [TOP,.97]


def test_coincident_and_almost_coincident_coordinates_retain_every_number():
    coords = [[3,1.],[1,.5],[0,0],[1,.5],[0,0],[0,1.e-15],[3,1.-1.e-15]]
    layout = Layout("strip", [len(coords)], placement=coords)
    assert layout.perm.tolist() == [6,3,0,4,1,2,5]
    assert np.all((0 <= layout.a0) & (layout.a0 < layout.a1) & (layout.a1 <= 1))
    image = np.full((66,160,3), 103, np.uint8)
    for c in (sample_rectangles(image,layout.rects(.12)*(160,66,160,66)),
              sample_anime(image,layout,(.25,2.2,159.3,65.2),.12,.34)):
        np.testing.assert_allclose(c,103,atol=.001)
        np.testing.assert_array_equal(c[layout.perm[1]], c[layout.perm[3]])
    assert placement.points(layout) == coords


def test_intervals_are_local_and_neighbors_do_not_bridge_empty_spaces():
    coords = [[LEFT,0],[LEFT,.04],[LEFT,.75],[LEFT,.99],[TOP,.01],[TOP,.4],[BOTTOM,.99]]
    layout = Layout("perim3",[2,3,2],placement=coords)
    assert layout.linked.tolist() == [True,False,False,True,False,False]
    assert layout.wrap
    assert layout.neighbors(np.arange(7)==0).tolist() == [True,True,False,False,False,False,True]
    assert layout.neighbors(np.arange(7)==2).sum() == 1
    assert layout.neighbors(np.arange(7)==3).tolist() == [False,False,False,True,True,False,False]
    assert layout.a1[1] == pytest.approx(.06)
    assert layout.a0[2] > .6
    assert layout.a1[5] < .5


@pytest.mark.parametrize("bounds", [(0,0,160,90), (14.1,8.5,148.2,83.4)])
def test_anime_and_edge_sampling_use_the_same_tangents_after_crop(bounds):
    data = [[BOTTOM,.21],[LEFT,.17],[RIGHT,.81],[TOP,.76],[TOP,.77]]
    layout = Layout("strip",[5],True,1,placement=data)
    y,x = np.mgrid[0:90,0:160]
    image = np.stack((x,y,x*0+67),axis=2).astype(np.uint8)
    x0,y0,x1,y1 = bounds
    w,h = x1-x0,y1-y0
    rects = layout.rects(.12)*(w,h,w,h)+(x0,y0,x0,y0)
    ordinary = sample_rectangles(image,rects)
    anime = sample_anime(image,layout,bounds,.12,.34)
    for i, (side,t) in enumerate(data):
        logical = layout.perm[i]
        axis = 1 if side in (LEFT,RIGHT) else 0
        centre = (x0,y0)[axis] + (w,h)[axis] * (1-t if side in (LEFT,BOTTOM) else t)
        assert ordinary[logical,axis] == pytest.approx(centre-.5, abs=.51)
        assert anime[logical,axis] == pytest.approx(ordinary[logical,axis], abs=.001)


@pytest.mark.parametrize("sampling", ["edges","anime"])
@pytest.mark.parametrize("letterbox", [False, True])
def test_sample_then_packet_then_factory_reset(wire, sampling, letterbox):
    cfg, engine, tick, path = wire
    cfg.set("sync_sampling", sampling)
    engine.capture.fullscreen = True
    full = np.full((90,160,3),70,np.uint8)
    if letterbox:
        full[:11] = full[-11:] = 0
    scene = full.copy()
    scene[53:79 if letterbox else 90,72:88] = 192
    # Wait out the initial format detection and the cinema transition.
    for _ in range(50):
        factory = tick(scene)
    assert engine._xfade_from is None
    selected = 13
    base = engine.layout
    draft = placement.points(base)
    draft[selected] = [BOTTOM, .5]
    placement.save(cfg,engine,base,draft)
    draft[selected][1] = .25
    moved = tick(scene)
    assert placement.is_custom(engine.layout)
    assert placement.points(engine.layout)[selected] == [BOTTOM,.5]
    assert np.flatnonzero((moved!=factory).any(axis=1)).tolist() == [selected]
    assert moved[selected,0] >= 175
    if letterbox:
        assert engine.auto_view["bounds"] == (11,79,0,160)
    assert engine.preview_zone("strip",[base.n],False,0,cfg["color_order"],[selected])
    assert np.flatnonzero(tick(scene).max(axis=1)).tolist() == [selected]
    engine.end_zone_preview()
    old = engine.layout
    placement.save(cfg,engine,old,placement.defaults(old))
    np.testing.assert_array_equal(tick(scene), factory)
    assert not placement.is_custom(engine.layout) and cfg["led_placement"] is None
    assert cfg["reverse"] is True and cfg["offset"] == -9
    assert json.loads(path.read_text(encoding="utf8"))["future_field"] == {"keep":23}


@pytest.mark.parametrize("bad", [
    8, None, {}, [], [[0,0],[1,1]], [[True,.5]], [[1,False]], [[1,.5,.6]], [[1]],
    [[0.,.5]], [[-1,.5]], [[4,.5]], [[0,-.1]], [[0,1.1]], [[1,".5"]],
    [[1,float("nan")]], [[2,float("inf")]], [{"side":1,"t":.2}],
])
def test_invalid_coordinates_rejected(bad):
    with pytest.raises(ValueError):
        placement.validate(bad, 1)


def test_full_size_mapping_and_upper_limit():
    coords = [[i%4, (i//4+.5)/300] for i in range(1200)]
    x = Layout("perim4", [300]*4, True, -7, placement=coords)
    assert placement.points(x) == coords
    assert sorted(x.perm) == list(range(1200))
    with pytest.raises(ValueError):
        placement.validate(coords + [[0,0]],1201)


def test_compatibility_reuse_and_isolated_updates(wire):
    cfg, engine, tick, path = wire
    data = placement.points(engine.layout)
    data[22] = [BOTTOM,.5]
    placement.save(cfg,engine,engine.layout,data)
    original = engine._ensure_layout()
    assert engine._ensure_layout() is original
    fresh = Config(str(path))
    replay = Engine(fresh,demo=True)
    assert placement.points(replay._ensure_layout()) == data
    for key, value in [("model","SK0121"), ("reverse",False), ("offset",0)]:
        old = cfg[key]
        cfg.set(key,value)
        assert not placement.is_custom(engine._ensure_layout())
        cfg.set(key,old)
        assert placement.points(engine._ensure_layout()) == data
    placement.save(cfg,engine,engine.layout,None)
    assert not placement.is_custom(engine._ensure_layout())
    assert Config(str(path))["led_placement"] is None
    assert placement.points(replay._ensure_layout()) == data


def test_wrong_output_and_same_count_custom_geometry_do_not_reuse_points(wire):
    cfg, _, _, _path = wire
    cfg.set("output_type","adalight")
    cfg.set("generic_segments",[21,51,21,0])
    mock = Engine(cfg,demo=True)
    data = placement.points(mock._ensure_layout())
    data[4] = [3,.52]
    placement.save(cfg,mock,mock.layout,data)
    assert placement.is_custom(mock._ensure_layout())
    cfg.set("generic_segments",[23,47,23,0])
    assert not placement.is_custom(Engine(cfg,demo=True)._ensure_layout())
    cfg.set("generic_segments",[21,51,21,0])
    cfg.set("output_type","wled")
    assert not placement.is_custom(Engine(cfg,demo=True)._ensure_layout())


def test_changed_or_invalid_draft_cannot_save(wire):
    cfg, engine, _, path = wire
    layout = engine.layout
    before = path.read_bytes()
    with pytest.raises(ValueError):
        placement.save(cfg,engine,layout,[[1,.5]])
    cfg.set("offset",3)
    with pytest.raises(ValueError):
        placement.save(cfg,engine,layout,placement.points(layout))
    engine._ensure_layout()
    with pytest.raises(ValueError):
        placement.save(cfg,engine,layout,None)
    assert path.read_bytes() == before and cfg["led_placement"] is None


def test_atomic_failure_rolls_back_memory_and_file(wire, monkeypatch):
    cfg, engine, _, path = wire
    cfg.save()
    cfg.set("brightness", 73)
    previous = deepcopy(cfg.data), cfg.version, cfg.dirty, path.read_bytes()
    data = placement.points(engine.layout)
    data[4] = [BOTTOM, .4]
    def fail(*a):
        raise OSError("offline test")
    monkeypatch.setattr("ambiluz.config.os.replace", fail)
    with pytest.raises(OSError, match="offline test"):
        placement.save(cfg,engine,engine.layout,data)
    assert (cfg.data,cfg.version,cfg.dirty,path.read_bytes()) == previous
    assert not list(path.parent.glob("*.tmp"))
    assert not placement.is_custom(engine._ensure_layout())


def test_partial_or_corrupt_config_does_not_activate(wire):
    cfg, engine, _, path = wire
    data = placement.points(engine.layout)
    data[4] = [BOTTOM,.48]
    placement.save(cfg,engine,engine.layout,data)
    record = cfg["led_placement"]
    for bad in ([], "x", dict(record,points=data[:-1]), dict(record,offset=False),
                dict(record,kind="x"), dict(record,segments=[-4]), dict(record,model=None)):
        path.write_text(json.dumps({"led_placement":bad,"config_version":2}),encoding="utf8")
        fresh = Config(str(path))
        assert fresh["led_placement"] is None


def test_edit_during_aspect_transition_preserves_each_wire_anchor(wire):
    cfg, engine, tick, _ = wire
    engine.capture.fullscreen = True
    frame = np.full((90,160,3),70,np.uint8)
    frame[:11] = frame[-11:] = 0
    for _ in range(20):
        packet = tick(frame)
    assert engine._xfade_from is not None
    old = engine.layout
    anchor = engine._xfade_from[old.perm].copy()
    prior = engine._last_logical[old.perm].copy()
    coords = placement.points(old)
    coords[13], coords[40] = coords[40], coords[13]
    placement.save(cfg,engine,old,coords)
    new = engine._ensure_layout()
    np.testing.assert_array_equal(engine._xfade_from[new.perm], anchor)
    np.testing.assert_array_equal(engine._last_logical[new.perm], prior)
    sent = tick(frame)
    assert int(packet[40,0]) < int(sent[40,0]) < 25
    assert engine._xfade_from is not None
