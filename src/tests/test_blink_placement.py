"""Replay an explicit LED path without a screen, serial device or user profile."""
import json
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from ambiluz.blink import BlinkBuffer, FIELDS, _load, replay_file
from ambiluz.config import DEFAULTS
from ambiluz.layout import Layout


# Wire order deliberately crosses sides, has a duplicate and includes both
# endpoints. The base model has no bottom edge. Its counts still sum to 8.
POINTS = [[2, .2], [0, .75], [3, 1], [0, .15], [1, .8], [1, .1], [2, .2], [3, 0]]
WIRE = [4, 1, 7, 0, 3, 2, 5, 6]


def layout(points):
    return Layout("perim3", [2, 4, 2], True, 2, placement=points)


def source(points=POINTS):
    cfg = dict(DEFAULTS, sync_smooth=45, sync_smooth_enabled=False, sync_protection=False,
               brightness=100, brightness_limit=100, wb_r=100, wb_g=100, wb_b=100,
               reverse=True, offset=2, color_order="GBR",
               port="PRIVATE_PORT", anime_keywords="PRIVATE_TITLE", sync_region="full")
    return SimpleNamespace(
        layout=layout(points), cfg=cfg, _trims=None, _ska_balance=False,
        _blink_mode="sample", _blink_full=False, active_sync_region="full",
        border_crop=None, _blink_fade=1., _step="bypass",
        metrics=SimpleNamespace(submit_ms=0.), demo=True,
        _output={"output_type": "skydimo"}, _focus_serial=0,
        preview_frame=b"PRIVATE_SCREEN", path="PRIVATE_PATH",
    )


def append(buffer, engine, index, sent=8):
    # Synthetic logical RGB triples. The expected wire order is independent
    # of Layout.perm and also exercises non-RGB channel order and short writes.
    colors = (np.arange(24).reshape(8, 3) * 9 + index).astype("<f4")
    engine._blink_zones = colors.tobytes()
    engine._grab_id = index
    engine._tick_time = index / 10
    order = WIRE if engine.layout.placement is not None else [5, 4, 3, 2, 1, 0, 7, 6]
    data = colors[order][:, [1, 2, 0]].astype(np.uint8).tobytes()
    buffer.add(engine, .1, sent, data)


def trace(directory, points=POINTS):
    buffer, engine = BlinkBuffer(), source(points)
    for i in range(16):
        append(buffer, engine, i, {14: 3, 15: 0}.get(i, 8))
    return buffer.save(directory)


def test_manual_trace_roundtrip_and_privacy(tmp_path):
    file = trace(tmp_path)
    text = file.read_text(encoding="utf8")
    assert "PRIVATE_" not in text
    obj = json.loads(text)
    assert set(obj["settings"]) == set(FIELDS) | {"placement"}
    assert text.count('"placement"') == 1
    assert obj["settings"]["placement"] == POINTS
    kind, segments, cfg, rows = _load(file)
    restored = Layout(kind, segments, cfg["reverse"], cfg["offset"], placement=cfg["placement"])
    assert restored.perm.tolist() == WIRE
    assert len(rows[14]["output"]) == 9 and rows[15]["output"] == b""
    result = replay_file(file)
    assert result["checked"] == 5
    assert result["different"] == result["max_error"] == 0


def test_manual_sampling_engine_to_replay(tmp_path, monkeypatch):
    from ambiluz.config import Config
    from ambiluz.engine import Engine

    cfg = Config(str(tmp_path / "absent.json"))
    cfg.data.update(
        model="custom", custom_segments=[2, 4, 2, 0], reverse=True, offset=2,
        color_order="BRG", sync_region="full", sync_blackborder=False,
        led_placement=dict(model="custom", kind="perim3", output="skydimo",
                           segments=[2, 4, 2], reverse=True, offset=2, points=POINTS),
    )
    e = Engine(cfg, demo=True)
    monkeypatch.setattr(e, "_ensure_device", lambda now: True)
    e.dev = SimpleNamespace(model="Memory", send_frame=lambda data, now, allow_short: len(data)//3)
    e.capture.state = "running"
    y, x = np.indices((66, 160))
    frame = np.stack((x+10, 3*y, x+y), axis=2).astype(np.uint8)
    monkeypatch.setattr(e.capture, "sync_snapshot", lambda: (frame, seq, False, 0))
    for seq in range(48):
        e._frame(1. + seq/30, 1/30)
    assert e.layout.perm.tolist() == WIRE
    file = e.save_blink()
    _, _, settings, rows = _load(file)
    assert settings["placement"] == POINTS
    assert rows[-1]["zones"].shape == (8, 3)
    assert rows[-1]["simulated"]
    summary = replay_file(file)
    assert summary["checked"] >= 16 and summary["max_error"] == 0


def test_manual_cli_detects_wrong_wire_order(tmp_path):
    file = trace(tmp_path)
    cmd = [sys.executable, "-B", "-X", "utf8", "-m", "ambiluz",
           "--replay-blink", str(file), "--verify-blink"]

    def verify():
        run = subprocess.run(cmd, capture_output=True, timeout=15,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        assert run.returncode in (0, 1), run.stderr
        return run.returncode, json.loads(run.stdout)["different"]

    assert verify() == (0, 0)
    obj = json.loads(file.read_text(encoding="utf8"))
    points = obj["settings"]["placement"]
    points[0], points[1] = points[1], points[0]
    file.write_text(json.dumps(obj), encoding="utf8")
    assert verify() == (1, 5)


def test_same_size_edit_and_reset_flush_old_geometry(tmp_path):
    buffer, engine = BlinkBuffer(), source()
    append(buffer, engine, 0)
    append(buffer, engine, 1)
    assert buffer.stats()["frames"] == 2
    # Moving inside the same logical cell preserves both counts and perm.
    changed = [[2, .19], *POINTS[1:]]
    engine.layout = layout(changed)
    append(buffer, engine, 2)
    assert buffer.stats()["frames"] == 1
    assert _load(buffer.save(tmp_path))[2]["placement"] == changed
    engine.layout = layout(None)
    append(buffer, engine, 3)
    assert buffer.stats()["frames"] == 1
    assert "placement" not in _load(buffer.save(tmp_path))[2]


def test_standard_layout_stays_compatible_with_204(tmp_path):
    file = trace(tmp_path, None)
    obj = json.loads(file.read_text(encoding="utf8"))
    # Freeze the 2.0.4 settings contract independently of the current writer.
    assert obj["settings"] == {
        "sync_region": "full", "sync_smooth": 45, "sync_smooth_enabled": False,
        "sync_protection": False, "brightness": 100, "brightness_limit": 100,
        "wb_r": 100, "wb_g": 100, "wb_b": 100, "reverse": True, "offset": 2,
        "color_order": "GBR",
    }
    assert "placement" not in obj
    obj["build"] = "2.0.4+prism.1"
    file.write_text(json.dumps(obj), encoding="utf8")
    result = replay_file(file)
    assert result["checked"] == 5 and result["max_error"] == 0


@pytest.mark.parametrize("bad", [
    None, [], POINTS[:-1], POINTS + [[0, 0]], {"path": "invalid"},
    [[True, .5]] * 8, [[0, False]] * 8, [[4, .5]] * 8, [[0, -1]] * 8,
    [[2, 1.01]] * 8, [[0, float("nan")]] * 8, [[2, float("inf")]] * 8,
    [[0, .5, "extra"]] * 8, [[.5, 1]] * 8, [[0, "1"]] * 8,
])
def test_malformed_placement_is_never_treated_as_standard(tmp_path, bad):
    file = trace(tmp_path)
    obj = json.loads(file.read_text(encoding="utf8"))
    obj["settings"]["placement"] = bad
    file.write_text(json.dumps(obj), encoding="utf8")
    with pytest.raises(ValueError):
        replay_file(file)
