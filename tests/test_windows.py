"""Windows backends that can be tested without the LED strip."""
import numpy as np


def test_downscale_any_resolution():
    from ambiluz.capture import downscale, small_size
    for w, h in [(1920, 1080), (2560, 1440), (3840, 2160), (3440, 1440), (1366, 768), (1080, 1920)]:
        W, H = small_size(w, h, 160)
        img = np.zeros((h, w, 4), np.uint8)
        img[:, : w // 2] = (255, 0, 0, 255)          # BGRA: left half blue
        img[:, w // 2:] = (0, 0, 255, 255)           # right half red
        out = downscale(img, W, H)
        assert out.shape == (H, W, 3) and out.dtype == np.uint8 and W == 160
        assert tuple(out[H // 2, 2]) == (0, 0, 255)   # RGB: blue on the left
        assert tuple(out[H // 2, -3]) == (255, 0, 0)  # red on the right


def test_monitors_and_ports_shape():
    from ambiluz.capture import monitors
    from ambiluz.device import list_ports
    for m in monitors():
        assert len(m) == 6 and m[3] > 0 and m[4] > 0
    for p in list_ports():
        assert set(p) == {"path", "vid", "pid", "likely"} and p["path"].upper().startswith("COM")


def test_config_in_appdata(monkeypatch):  # noqa: D103
    import importlib
    monkeypatch.delenv("AMBILUZ_CONFIG_DIR", raising=False)
    monkeypatch.setenv("APPDATA", r"C:\fake\Roaming")
    from ambiluz import config
    importlib.reload(config)
    try:
        assert config.CONFIG_PATH == r"C:\fake\Roaming\Ambiluz\config.json"
    finally:
        monkeypatch.undo()
        importlib.reload(config)
