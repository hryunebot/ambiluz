"""Voluntary, time-limited Opera probe. No Prism engine, serial or capture."""
import sys
import time
from pathlib import Path

from . import opera_address as opera
from .config import Config
from .site_sampler import SiteSampler


def _test_uia():
    # Instantiate the actual Windows client on a worker without touching an HWND.
    from concurrent.futures import ThreadPoolExecutor
    from unittest.mock import patch
    def check():
        def synthetic(ui, hwnd, owner, valid):
            return bool(ui.ControlViewWalker)
        with patch.object(opera, "_read_field", synthetic):
            return opera._address(0, (0, 0), lambda: True)
    with ThreadPoolExecutor(max_workers=1) as worker:
        if worker.submit(check).result(timeout=8) is not True:
            raise RuntimeError("UIA unavailable")
    print("OperaCheck: Windows UI Automation client OK (offline, no windows inspected).")
    return 0


def inspect(cfg, *, duration=30., clock=time.perf_counter, sleep=time.sleep):
    """One transient status only. Always turn off the title fallback here."""
    cfg.set("sync_sampling", "auto")
    cfg.set("title_fallback", False)
    sampler = SiteSampler()
    previous = None
    last_choice = None
    active = False
    end = clock() + duration
    try:
        while clock() < end:
            now = clock()
            hwnd = opera.win._user32.GetForegroundWindow()
            owner = opera.opera_owner(hwnd)
            anime, reason = sampler.poll(hwnd if owner else None, now, cfg, lambda: clock() < end)
            mode = "Аниме" if anime else "Края"
            if not owner:
                line = "Ожидаю активную Opera"
            else:
                active = True
                detail = {"site":"По сайту", "unknown":"Без правила",
                          "pending":"Ожидание", "unavailable":"Нет адреса"}.get(reason, "Нет адреса")
                line = f"{mode}  |  {detail}"
                if reason in ("site", "unknown"):
                    last_choice = line
            status = f"{line}  |  {int(end-now)+1} с"
            if status != previous:
                print("\r" + status.ljust(55), end="", flush=True)
                previous = status
            sleep(.033 if owner else .15)
    finally:
        sampler.reset()
        print()
    if last_choice is not None:
        print("Домен получен. Последнее подтверждённое решение — " + last_choice)
        print("Адрес и заголовок не сохранялись.")
        return 0
    if active:
        print("Домен не подтверждён. Проверьте видимость строки и выйдите из редактирования.")
    else:
        print("Активного окна Opera за время проверки не было.")
    return 1


def main():
    if sys.argv[1:] == ["--self-check"]:
        return _test_uia()
    if sys.argv[1:]:
        return 2
    print("Проверка Opera на 30 секунд. Откройте уже загруженную вкладку.")
    print("Адресная строка должна быть видна. Не вводите текст в неё.")
    print("Только локально, без захвата экрана, заголовков, сети и ленты.")
    try:
        return inspect(Config(str(Path(__file__).resolve().parents[1] / "profile" / "config.json")))
    except KeyboardInterrupt:
        return 1
    except Exception:
        print("Проверка недоступна.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
