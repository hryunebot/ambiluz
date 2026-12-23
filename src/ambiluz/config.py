import json
import os
import threading

from .capture_options import CAPTURE_DEFAULTS
from .profiles import PROFILE_DEFAULTS


def _config_dir():
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "profile"))


CONFIG_DIR = _config_dir()
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

DEFAULTS = {
    # general
    "power": True,
    "mode": "sync",                 # sync | flow | mono | music | race
    "brightness": 80,
    # dispositivo / instalación
    "port": "auto",
    "output_type": "skydimo",
    "generic_port": "",
    "generic_baud": 115200,
    "generic_segments": [0, 0, 0, 0],
    "wled_ip": "",
    "color_profiles": {},
    "led_placement": None,
    "model": "auto",                # auto | SK0127 | ... | custom
    "custom_segments": [17, 31, 17, 0],
    "reverse": False,
    "offset": 0,
    "color_order": "RGB",
    "fps": 30,
    "short_frames_enabled": False,
    "wb_r": 100, "wb_g": 100, "wb_b": 100,
    # sincronización con pantalla
    "sync_region": "auto",          # auto | full | top | bottom | left | right | movie
    "sync_smooth": 45,
    "sync_smooth_enabled": True,
    "sync_protection": True,
    "sync_blackborder": True,
    "sync_depth": 12,
    "sync_sampling": "edges",
    "anime_depth": 34,
    "site_rules": {},
    "title_fallback": False,
    "anime_keywords": "аниме, аніме, anime, ани, ani, ані",
    "sync_saturation": 115,
    "sync_gamma": 15,               # /10
    "sync_minlevel": 3,
    "monitor": -1,                  # index, left to right (-1 = primary)
    "capture_backend": "auto",      # auto | dxgi | gdi
    # flujo
    "flow_effect": "rainbow",
    "flow_palette": "Aurora",
    "flow_speed": 35,
    "flow_scale": 35,
    "flow_reverse": False,
    # monocromo
    "mono_color": "#ff8a2a",
    "mono_effect": "static",
    "mono_speed": 30,
    # música
    "music_style": "spectrum",
    "music_sensitivity": 55,
    "music_smooth": 45,
    "music_colormode": "rainbow",   # rainbow | palette | fixed
    "music_palette": "Neón",
    "music_color": "#00aaff",
    "music_device": "@DEFAULT_MONITOR@",
    # carrera (跑马灯)
    "race_style": "race",
    "race_speed": 45,
    "race_count": 4,
    "race_length": 30,
    "race_palette": "Arcoíris",
    "race_reverse": False,
    # sistema
    "off_on_lock": True,
    "autostart": False,
    "close_to_tray": True,
    "language": "auto",
    "config_version": 2,
    "brightness_limit": 100,
    **PROFILE_DEFAULTS,
    **CAPTURE_DEFAULTS,
}


class Config:
    def __init__(self, path=CONFIG_PATH):
        self.path = os.fspath(path)
        self._extra = {}
        from copy import deepcopy
        self.data = deepcopy(DEFAULTS)
        self.lock = threading.RLock()
        self.dirty = False
        self.version = 0
        try:
            with open(path, encoding="utf-8") as f:
                saved = json.load(f)
            if not isinstance(saved, dict):
                raise ValueError("Expected a settings object")
            self._extra = {k: v for k, v in saved.items() if k not in DEFAULTS}
            for k, v in saved.items():
                if k in DEFAULTS:
                    self.data[k] = v
            if int(saved.get("config_version", 1)) < 2:
                # Portable profiles never enable Windows startup.
                self.data["autostart"] = False
                self.data["config_version"] = 2
                self.dirty = True
        except (OSError, ValueError):
            pass
        from .placement import valid_record
        try:
            self.data["led_placement"] = valid_record(self.data["led_placement"])
        except ValueError:
            self.data["led_placement"] = None
        from .site_rules import valid_rules
        try:
            self.data["site_rules"] = valid_rules(self.data["site_rules"])
        except ValueError:
            self.data["site_rules"] = {}
        self.data["title_fallback"] = self.data["title_fallback"] is True
        words = self.data["anime_keywords"]
        if not isinstance(words, str) or len(words) > 512:
            self.data["anime_keywords"] = ""
        if self.data["sync_sampling"] not in ("edges", "anime", "auto"):
            self.data["sync_sampling"] = "edges"
        depth = self.data["anime_depth"]
        self.data["anime_depth"] = min(45, max(20, depth)) if type(depth) is int else 34

    def __getitem__(self, k):
        return self.data.get(k, DEFAULTS.get(k))

    def set(self, k, v):
        with self.lock:
            if self.data.get(k) != v:
                self.data[k] = v
                self.dirty = True
                self.version += 1

    def select_sync_region(self, region):
        with self.lock:
            if region in ("full", "movie"):
                self.set("sync_blackborder", region == "movie")
            self.set("sync_region", region)

    def save(self, force=False):
        with self.lock:
            if not (self.dirty or force):
                return
            from tempfile import NamedTemporaryFile
            folder = os.path.dirname(os.path.abspath(self.path))
            os.makedirs(folder, exist_ok=True)
            # Keep the original intact until the complete JSON has been closed.
            tmp = NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".tmp",
                                     dir=folder, delete=False)
            try:
                with tmp:
                    json.dump({**self._extra, **self.data}, tmp, indent=2, ensure_ascii=False)
                os.replace(tmp.name, self.path)
            finally:
                try:
                    os.unlink(tmp.name)
                except FileNotFoundError:
                    pass
            self.dirty = False
