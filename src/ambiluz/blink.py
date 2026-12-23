"""Five seconds of per-LED samples. No screen images, window names or device IDs."""
from collections import deque
from datetime import datetime
import json
import math
from pathlib import Path
import threading
import time

import numpy as np

from . import __version__
from .layout import Layout, SIDES
from .calibration import ANCHORS, normalize

FORMAT = "ambiluz-led-1"
MAX_FRAMES = 305
MAX_LEDS = 1200
WINDOW = 5.0
FIELDS = ("sync_region", "sync_smooth", "sync_smooth_enabled", "sync_protection",
          "brightness", "brightness_limit", "wb_r", "wb_g", "wb_b", "reverse", "offset", "color_order")
REGIONS = ("auto", "full", "movie", "left", "right", "top", "bottom")


class BlinkBuffer:
    def __init__(self):
        self._lock = threading.Lock()
        self._rows = deque(maxlen=MAX_FRAMES)
        self._key = None

    def clear(self):
        with self._lock:
            self._rows.clear()
            self._key = None

    def _trim(self, stamp):
        while self._rows and stamp - self._rows[0][0] > WINDOW:
            self._rows.popleft()

    def add(self, engine, dt, sent, data):
        layout = engine.layout
        if layout is None or not 1 <= layout.n <= MAX_LEDS:
            self.clear()
            return
        cfg = engine.cfg
        trims = engine._trims
        offsets = trims.astype(np.int8).tobytes() if trims is not None else b""
        # Layout owns an immutable tuple in cable order. Reuse it without
        # copying points on each tick. Even a same-size edit starts a new trace.
        key = (layout.kind, tuple(layout.segments), tuple(cfg[k] for k in FIELDS),
               engine._ska_balance, offsets, layout.placement)
        now = float(engine._tick_time)
        zones = engine._blink_zones
        # Store immutable bytes only. A prefix transmission updates just its
        # first sent LEDs. No write on static frames is recorded as zero.
        item = dict(dt=float(dt), mode=engine._blink_mode,
                    fullscreen=bool(engine._blink_full), area=engine.active_sync_region,
                    crop=tuple(map(int, engine.border_crop)) if engine.border_crop else None,
                    fade=float(engine._blink_fade), zones=zones,
                    sent=int(sent), output=data[:3*sent], stage=engine._step,
                    submit_ms=engine.metrics.submit_ms,
                    simulated=bool(engine.demo),
                    skydimo=engine._output["output_type"]=="skydimo")
        stamp = time.monotonic()
        with self._lock:
            if key != self._key or (self._rows and now < self._rows[-1][1]):
                self._rows.clear()
                self._key = key
            self._trim(stamp)
            while self._rows and now - self._rows[0][1] > WINDOW:
                self._rows.popleft()
            self._rows.append((stamp, now, engine._grab_id, engine._focus_serial, item))

    def _snapshot(self):
        with self._lock:
            self._trim(time.monotonic())
            return self._key, tuple(self._rows)

    def stats(self):
        _, rows = self._snapshot()
        return {"frames": len(rows), "seconds": round(rows[-1][1] - rows[0][1], 3) if rows else 0}

    def save(self, directory):
        key, rows = self._snapshot()
        if not rows or not any(row[4]["zones"] is not None for row in rows):
            raise ValueError("No recent sync samples")
        kind, segments, settings, ska, offsets, placement = key
        frames = []
        last_grab = last_focus = None
        for _, now, grab, focus, row in rows:
            # Only relative timing and change flags leave the process.
            frames.append(dict(row, t=now - rows[0][1], fresh=grab != last_grab,
                               focus=bool(frames and focus != last_focus),
                               zones=row["zones"].hex() if row["zones"] is not None else None,
                               output=row["output"].hex()))
            frame = frames[-1]
            if frame.pop("skydimo") and row["sent"]:
                # SerialDevice.send's exact successfully written header + RGB prefix.
                frame["packet"] = (b"Ada\x00"+row["sent"].to_bytes(2,"big")+row["output"]).hex()
            last_grab, last_focus = grab, focus
        payload = dict(format=FORMAT, build=__version__, kind=kind, segments=segments,
                       ska_balance=ska,
                       trims=dict(zip(ANCHORS, np.frombuffer(offsets, np.int8).reshape(-1, 3).tolist())),
                       settings=dict(zip(FIELDS, settings)), frames=frames)
        if placement is not None:
            # One geometry per trace. Older readers reject unknown settings
            # instead of silently replaying a manual cable as a standard one.
            payload["settings"]["placement"] = placement
        encoded = json.dumps(payload, separators=(",", ":"), allow_nan=False)
        directory = Path(directory).resolve()
        directory.mkdir(exist_ok=True, parents=True)
        path = directory / datetime.now().strftime("blink-%Y%m%d-%H%M%S-%f.json")
        with path.open("x", encoding="utf8") as f:
            f.write(encoded)
        return path


def _require(condition):
    if not condition:
        raise ValueError("Malformed or unsupported LED trace")


def _number(value, low, high):
    _require(type(value) in (int, float) and low <= value <= high and math.isfinite(value))


def _load(path):
    # Read data, never Python objects. Replays have no access to ports or
    # system settings. Limit sizes before allocating layouts or NumPy arrays.
    with Path(path).open("rb") as f:
        raw = f.read(16_000_001)
    _require(len(raw) <= 16_000_000)
    obj = json.loads(raw.decode("utf-8"))
    _require(isinstance(obj, dict) and obj.get("format") == FORMAT)
    kind, segments, cfg = obj["kind"], obj["segments"], obj["settings"]
    _require(kind in SIDES and type(segments) is list and len(segments) == len(SIDES[kind]))
    _require(all(type(v) is int and v >= 0 for v in segments))
    n = sum(segments)
    _require(type(cfg) is dict)
    cfg.setdefault("brightness_limit", 100)
    _require(type(cfg["brightness_limit"]) is int and 1 <= cfg["brightness_limit"] <= 100)
    _require(1 <= n <= MAX_LEDS and set(cfg) - {"placement"} == set(FIELDS))
    if "placement" in cfg:
        from .placement import validate
        cfg["placement"] = validate(cfg["placement"], n)
    _require(cfg["sync_region"] in REGIONS and cfg["color_order"] in
             ("RGB", "RBG", "GRB", "GBR", "BGR", "BRG"))
    for k in ("sync_smooth_enabled", "sync_protection", "reverse"):
        _require(type(cfg[k]) is bool)
    for k in ("sync_smooth", "brightness", "wb_r", "wb_g", "wb_b", "offset"):
        _require(type(cfg[k]) is int)
        _number(cfg[k], -100000 if k == "offset" else 0,
                100000 if k == "offset" else (100 if k in ("brightness", "sync_smooth") else 300))
    _require(type(obj["ska_balance"]) is bool)
    _require(obj["trims"] == {} or normalize(obj["trims"]) == obj["trims"])
    cfg["model"] = "SKA134" if obj["ska_balance"] else "custom"
    cfg["color_profiles"] = {"skydimo": obj["trims"]}
    frames = obj["frames"]
    _require(type(frames) is list and 0 < len(frames) <= MAX_FRAMES)
    t = 0.
    for row in frames:
        _require(type(row) is dict)
        _number(row["t"], t, WINDOW+.000001)
        t = row["t"]
        _number(row["dt"], 0, 1)
        _number(row["fade"], 0, 1)
        _require(row["mode"] in ("sample", "repeat", "bars", "missing"))
        _require(row["area"] in REGIONS)
        _require(all(type(row[k]) is bool for k in ("fresh", "focus", "fullscreen")))
        crop = row["crop"]
        if crop is not None:
            _require(type(crop) is list and len(crop) == 6 and
                     all(type(x) is int and 0 <= x <= 100000 for x in crop))
        if row["mode"] == "sample":
            _require(type(row["zones"]) is str and len(row["zones"]) == n * 24)
            a = np.frombuffer(bytes.fromhex(row["zones"]), dtype="<f4").reshape(n, 3)
            _require(np.isfinite(a).all() and a.min() >= -.1 and a.max() <= 255.1)
            row["zones"] = a
        else:
            _require(row["zones"] is None)
        _require(type(row["sent"]) is int and 0 <= row["sent"] <= n)
        _require(type(row["output"]) is str and len(row["output"]) == row["sent"] * 6)
        row["output"] = bytes.fromhex(row["output"])
        _require(len(row["output"]) == row["sent"] * 3)
    _require(any(row["mode"] == "sample" for row in frames))
    return kind, segments, cfg, frames


def replay_file(path, protection=None):
    """Run the production filters and channel mapping with a memory-only sink."""
    from .config import DEFAULTS
    from .engine import Engine

    try:
        kind, segments, settings, frames = _load(path)
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError("Incomplete LED trace") from exc

    class Output:
        model = "Replay"

        def send_frame(self, data, now, allow_short):
            self.data = data
            return len(data) // 3

    class ReplayEngine(Engine):
        def _subscribe_power_events(self):
            pass

        def _ensure_device(self, now):
            return True

        def _ensure_layout(self):
            return self.layout

        def _sync(self, layout, dt):
            row = self.row
            self._grab_id = self.seq
            self._focus_serial += int(row["focus"])
            area = row["area"]
            crop = tuple(row["crop"]) if row["crop"] else None
            full = row["fullscreen"]
            selection = (self.cfg["sync_region"], full and self.cfg["sync_region"] == "auto")
            if selection != self._sync_selection:
                self._dip_guard.reset()
                self._sync_selection = selection
            if row["mode"] == "missing":
                self._grab_id = None
                self._last_raw = self._pending_sample = None
                self._dip_guard.reset()
                self._sync_prev = self._sync_prev * math.exp(-dt * .5)
                return self._sync_prev
            self.auto_view = {"fullscreen": full} if selection[0] == "auto" else {}
            if row["mode"] in ("repeat", "bars"):
                return self._sync_prev
            if selection[1] and crop != self.border_crop:
                self._ramp = self._last_raw = None
            self.border_crop = crop
            self.active_sync_region = area
            h, w = crop[-2:] if crop else (1, 1)
            return self._filter_zones(layout, dt, row["zones"].copy(), full,
                                      area, (self.seq, selection, self._layout_key), h, w)

    placement = settings.pop("placement", None)
    cfg = dict(DEFAULTS, **settings)
    if protection is not None:
        cfg["sync_protection"] = protection == "on"
    e = ReplayEngine(cfg)
    e.dev = Output()
    e.capture.state = "running"   # _frame never starts a capture worker
    e.layout = Layout(kind, segments, cfg["reverse"], cfg["offset"], placement=placement)
    e._layout_key = (kind, tuple(segments), cfg["reverse"], cfg["offset"], e.layout.placement)
    e.seq = 0
    e._sync_prev = np.zeros((e.layout.n, 3), np.float32)
    # The first second primes history lost before the rolling window. Don't
    # claim equivalence for an incomplete warm-up or frames never transmitted.
    checked = different = peak = max_jump = 0
    last = None
    for row in frames:
        e.row = row
        e.seq += int(row["fresh"])
        e._fade = row["fade"]
        e._frame(1. + row["t"], row["dt"])
        result = np.frombuffer(e.dev.data, np.uint8).astype(np.int16)
        if row["t"] >= 1. and row["sent"] > 0:
            ref = np.frombuffer(row["output"], np.uint8)
            diff = int(np.abs(result[:len(ref)] - ref).max())
            checked += 1
            peak = max(diff, peak)
            different += int(diff > 2)
            if last is not None:
                max_jump = max(max_jump, int(np.abs(result - last).max()))
        last = result
    return dict(frames=len(frames), seconds=round(frames[-1]["t"], 3), leds=e.layout.n,
                protection=cfg["sync_protection"], checked=checked, different=different,
                max_error=peak, largest_step=max_jump,
                counters={k: e.diag.get(k, 0) for k in
                          ("dip_holds", "white_holds", "held", "limited_ticks", "switches")})
