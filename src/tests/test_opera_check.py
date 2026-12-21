from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from ambiluz import opera_check as check
from ambiluz.config import Config


@pytest.mark.parametrize("active,reason,expected", [
    (False,"unavailable",1), (True,"unavailable",1), (True,"site",0), (True,"unknown",0)])
def test_check_privacy_and_timeout(tmp_path,monkeypatch,active,reason,expected,capsys):
    profile = tmp_path / "candidate.json"
    cfg = Config(str(profile))
    cfg.set("title_fallback",True)
    state = SimpleNamespace(t=0.)
    def tick(dt):
        state.t += dt
    native = SimpleNamespace(GetForegroundWindow=lambda:123)
    monkeypatch.setattr(check.opera.win, "_user32", native)
    monkeypatch.setattr(check.opera, "opera_owner", lambda _:active)
    def sync(s, job):
        token, now, operation = job
        s.results.put((token, now, operation()))
    monkeypatch.setattr(check.SiteSampler, "_submit", sync)
    result = Mock(return_value=("anime" if reason == "site" else "edges", reason))
    monkeypatch.setattr(check.opera, "read_choice", result)
    assert check.inspect(cfg,duration=1.,clock=lambda:state.t,sleep=tick) == expected
    assert 1. <= state.t <= 1.16 and not profile.exists()
    assert bool(result.call_count) == active
    if active:
        assert all(not call.args[3] for call in result.call_args_list)
    output = capsys.readouterr().out
    assert ("Домен получен" in output) == (expected == 0)
    assert ("Аниме" in output) == (reason == "site")
    assert "https" not in output and ".me" not in output
