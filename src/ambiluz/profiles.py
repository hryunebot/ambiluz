"""Sync presets and the portable, connection-free calibration file format."""

from copy import deepcopy
import json
import os
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile

from . import calibration, models


_STABLE = dict(sync_region="auto", sync_blackborder=False, sync_smooth=10,
               sync_smooth_enabled=True, sync_protection=True)
PRESETS = {
    "stable": _STABLE,
    "cinema": dict(_STABLE, sync_smooth=35),
    "games": dict(_STABLE, sync_region="full", sync_smooth=3, sync_protection=False),
}
PROFILE_DEFAULTS = {**_STABLE, "sync_profile": "stable", "manual_sync": {}}
PROFILE_KEYS = tuple(_STABLE)


def _snapshot(cfg):
    return {key: cfg[key] for key in PROFILE_KEYS}


def _valid_snapshot(values):
    return (type(values) is dict and values.keys() == _STABLE.keys()
            and values["sync_region"] in ("auto", "full", "movie", "top", "bottom", "left", "right")
            and type(values["sync_smooth"]) is int and 0 <= values["sync_smooth"] <= 100
            and all(type(values[k]) is bool for k in
                    ("sync_blackborder", "sync_smooth_enabled", "sync_protection")))


def current_profile(cfg):
    """Treat edits from the UI, tray and external commands as manual settings."""
    name = cfg["sync_profile"]
    if isinstance(name, str) and PRESETS.get(name) == _snapshot(cfg):
        return name
    return "manual"


def _commit(cfg, changes, engine=None):
    """Save under the same lock as autosave. Preserve old values on failure."""
    old = {key: cfg[key] for key in changes}
    try:
        for key, value in changes.items():
            cfg.set(key, value)
        cfg.save()
    except OSError:
        for key, value in old.items():
            cfg.set(key, value)
        raise
    if engine is not None and "generic_segments" in changes:
        # Only publish the new geometry to the device thread after a successful save.
        try:
            engine.set_output({"generic_segments": changes["generic_segments"]})
        except ValueError:
            for key, value in old.items():
                cfg.set(key, value)
            cfg.save()
            raise CalibrationError("layout") from None


def apply_profile(cfg, name):
    """Switch only screen processing. Keep the last manual settings across restarts."""
    if name not in (*PRESETS, "manual"):
        raise ValueError("Unknown screen profile")
    with cfg.lock:
        before = _snapshot(cfg)
        manual = cfg["manual_sync"]
        if current_profile(cfg) == "manual" or not _valid_snapshot(manual):
            manual = before
        values = PRESETS[name] if name in PRESETS else manual
        _commit(cfg, {**values, "manual_sync": dict(manual), "sync_profile": name})


FORMAT = "AmbiluzStudio.calibration"
VERSION = 1
MAX_FILE_SIZE = 64 * 1024
_KEYS = {"format", "version", "model", "segments", "reverse", "offset",
         "color_order", "gamma", "wb", "brightness_limit", "adjustments"}


class CalibrationError(ValueError):
    """A safe translation key. Do not display arbitrary JSON or OS error text."""


def _check(condition, code="invalid"):
    if not condition:
        raise CalibrationError(code)


def _number(value, low, high):
    return type(value) is int and low <= value <= high


def _numbers(values, size, low, high):
    return (type(values) is list and len(values) == size
            and all(_number(n, low, high) for n in values))


def model_segments(model):
    """The file always uses left, top, right, bottom, regardless of layout kind."""
    kind, counts = models.MODELS[model]
    if kind == "sides2":
        return [counts[0], 0, counts[1], 0]
    if kind == "strip":
        return [0, sum(counts), 0, 0]
    return (counts + [0])[:4]


def validate_calibration(data):
    _check(type(data) is dict and data.get("format") == FORMAT)
    _check(type(data.get("version")) is int and data["version"] == VERSION, "version")
    _check(data.keys() == _KEYS)
    model, segments = data["model"], data["segments"]
    _check(type(model) is str and model in ("auto", "custom", *models.MODELS), "layout")
    if model != "auto" or segments is not None:
        _check(_numbers(segments, 4, 0, 300) and sum(segments) > 0, "layout")
        if model in models.MODELS:
            _check(segments == model_segments(model), "layout")
    _check(type(data["reverse"]) is bool and _number(data["offset"], -1200, 1200), "layout")
    _check(data["color_order"] in ("RGB", "GRB", "BRG", "RBG", "GBR", "BGR"))
    _check(_number(data["gamma"], 5, 30) and _numbers(data["wb"], 3, 0, 100))
    _check(_number(data["brightness_limit"], 1, 100))
    adj = data["adjustments"]
    _check(type(adj) is dict and adj.keys() == calibration.ANCHORS.keys())
    _check(all(_numbers(v, 3, -100, 100) for v in adj.values()))
    return deepcopy(data)


def calibration_data(cfg, engine=None):
    """Only export the current output's trims, never its address or device identifiers."""
    with cfg.lock:
        model = cfg["model"]
        if cfg["output_type"] != "skydimo":
            model, segments = "custom", cfg["generic_segments"]
        elif model == "auto":
            found = getattr(engine, "detected_model", None)
            segments = model_segments(found) if found in models.MODELS else None
        elif model == "custom":
            segments = cfg["custom_segments"]
        else:
            _check(type(model) is str and model in models.MODELS, "layout")
            segments = model_segments(model)
        return validate_calibration({
            "format": FORMAT, "version": VERSION, "model": model, "segments": segments,
            "reverse": cfg["reverse"], "offset": cfg["offset"],
            "color_order": cfg["color_order"], "gamma": cfg["sync_gamma"],
            "wb": [cfg[k] for k in ("wb_r", "wb_g", "wb_b")],
            "brightness_limit": cfg["brightness_limit"],
            "adjustments": calibration.current_profile(cfg),
        })


def apply_calibration(cfg, engine, data):
    """Apply the reviewed object, without reopening a possibly changed file."""
    data = validate_calibration(data)
    with cfg.lock:
        target = cfg["output_type"]
        _check(target in ("skydimo", "adalight", "wled"), "layout")
        profiles = dict(cfg["color_profiles"] or {})
        profiles[target] = data["adjustments"]
        changes = dict(reverse=data["reverse"], offset=data["offset"],
                       color_order=data["color_order"], sync_gamma=data["gamma"],
                       wb_r=data["wb"][0], wb_g=data["wb"][1], wb_b=data["wb"][2],
                       brightness_limit=data["brightness_limit"], color_profiles=profiles)
        if target == "skydimo":
            changes["model"] = data["model"]
            if data["model"] == "custom":
                changes["custom_segments"] = data["segments"]
        else:
            _check(data["segments"] is not None, "layout")
            if data["segments"] != cfg["generic_segments"]:
                changes["generic_segments"] = data["segments"]
        _commit(cfg, changes, engine)


def _local_json(path):
    p = Path(path)
    win = PureWindowsPath(path)
    reserved = os.path.isreserved(p) if hasattr(os.path, "isreserved") else win.is_reserved()
    _check(p.suffix.lower() == ".json" and ".." not in win.parts and "\x00" not in str(p) and
           not win.drive.startswith("\\\\") and not reserved and (not win.drive or win.is_absolute()) and
           all(":" not in part for part in win.parts if part != win.anchor), "path")
    _check(not p.is_symlink() and (not p.exists() or p.is_file()), "path")
    return p


def _unique(pairs):
    result = {}
    for key, value in pairs:
        _check(key not in result)
        result[key] = value
    return result


def read_calibration(path):
    p = _local_json(path)
    _check(p.is_file(), "path")
    with p.open("rb") as f:
        blob = f.read(MAX_FILE_SIZE + 1)
    _check(len(blob) <= MAX_FILE_SIZE, "too_large")
    try:
        doc = json.loads(blob.decode("utf-8-sig"), object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise CalibrationError("invalid") from None
    return validate_calibration(doc)


def write_calibration(path, cfg, engine=None):
    p = _local_json(path)
    _check(p.resolve() != Path(cfg.path).resolve(), "path")
    _check(not (p.exists() and Path(cfg.path).exists() and p.samefile(cfg.path)), "path")
    data = calibration_data(cfg, engine)
    temp = None
    try:
        with NamedTemporaryFile("w", encoding="utf-8", newline="\n", delete=False,
                               dir=p.parent, prefix=".ambiluz-", suffix=".tmp") as f:
            temp = Path(f.name)
            json.dump(data, f, ensure_ascii=False, allow_nan=False, indent=2)
            f.write("\n")
        os.replace(temp, p)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
