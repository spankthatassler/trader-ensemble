"""Regression tests: log pushing after a concurrent commit, failed tasks at the close, halted flatten."""
import os
import shutil
import subprocess
import sys
import types
from datetime import datetime, timezone

import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from bot import config, main, risk, session  # noqa: E402
from bot.broker import FakeBroker  # noqa: E402


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout


def test_save_survives_a_concurrent_commit(tmp_path, monkeypatch):
    origin, mine, other = tmp_path / "o.git", tmp_path / "mine", tmp_path / "other"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(mine)], check=True, capture_output=True)
    for d in ("logs", "state"):
        (mine / d).mkdir()
    (mine / "logs/equity.csv").write_text("time,equity\n")
    (mine / "state/state.json").write_text('{"peak": 1}\n')
    if os.path.exists(os.path.join(ROOT, ".gitattributes")):
        shutil.copy(os.path.join(ROOT, ".gitattributes"), mine / ".gitattributes")
    for k, v in [("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@example.com"),
                 ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@example.com")]:
        monkeypatch.setenv(k, v)
    git(mine, "add", "-A"), git(mine, "commit", "-qm", "init"), git(mine, "push", "-q", "origin", "main")
    subprocess.run(["git", "clone", "-q", str(origin), str(other)], check=True, capture_output=True)
    (other / "logs/equity.csv").write_text("time,equity\nother,1\n")
    (other / "state/state.json").write_text('{"peak": 2}\n')
    git(other, "commit", "-qam", "other"), git(other, "push", "-q")

    (mine / "logs/equity.csv").write_text("time,equity\nsession,1\n")
    (mine / "state/state.json").write_text('{"peak": 3}\n')
    monkeypatch.chdir(mine)
    assert session.save()
    pushed = git(origin, "show", "main:logs/equity.csv")
    assert "other,1" in pushed and "session,1" in pushed and "<<<<" not in pushed
    assert git(origin, "show", "main:state/state.json") == '{"peak": 3}\n'   # newest run wins


def test_task_that_never_succeeded_fails_the_job(monkeypatch):
    """Two failed flatten attempts, then the market closes: the job must not report success."""
    import alpaca.trading.client as ac
    now = [pd.Timestamp("2026-12-23 15:55", tz=session.NY)]
    close = pd.Timestamp("2026-12-23 16:00", tz=session.NY)

    class Client:
        def __init__(self, *a, **k): pass

        def get_clock(self):
            is_open = now[0] < close
            return types.SimpleNamespace(timestamp=now[0], is_open=is_open, next_close=close,
                                         next_open=pd.Timestamp("2026-12-24 09:30", tz=session.NY))

    def run_task(task):
        if task != "intraday":
            return True
        now[0] += pd.Timedelta(seconds=200)    # slow failure, e.g. a timeout
        return False

    monkeypatch.setattr(ac, "TradingClient", Client)
    monkeypatch.setenv("ALPACA_API_KEY", "x"), monkeypatch.setenv("ALPACA_SECRET_KEY", "x")
    monkeypatch.setattr(session, "run_task", run_task)
    monkeypatch.setattr(session, "save", lambda: True)
    monkeypatch.setattr(session, "time", types.SimpleNamespace(
        time=lambda: now[0].timestamp(), sleep=lambda s: now.__setitem__(0, now[0] + pd.Timedelta(seconds=s))))
    with pytest.raises(SystemExit, match="flatten2"):
        session.main()


def test_failed_drawdown_flatten_is_retried(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STATE_DIR", str(tmp_path))
    monkeypatch.setattr(config, "LOG_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DRY_RUN", False)

    class Flaky(FakeBroker):
        calls = 0

        def close_all(self):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("temporary")
            self.pos.clear()

    b = Flaky(equity=800, positions={"BTCUSD": 100.0})
    risk.save_state({"peak_equity": 1000, "halted": False, "halt_reason": "", "day": None, "day_start_equity": None})
    now = datetime(2027, 1, 4, tzinfo=timezone.utc)
    assert main.run("crypto", b, now=now) == 1
    assert main.run("crypto", b, now=now) == 0
    assert b.calls == 2 and b.pos == {}
    assert main.run("crypto", b, now=now) == 0 and b.calls == 2   # nothing left: no more close_all


def test_concurrent_log_lines_are_both_kept(tmp_path):
    """Two jobs append to the same CSV: the session's save must keep the other job's line too."""
    import os
    import shutil
    import subprocess
    from bot import session
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")

    def sh(cmd, cwd):
        subprocess.run(["bash", "-c", cmd], cwd=cwd, env=env, check=True)

    sh("git init -q --bare o.git && git clone -q o.git a", tmp_path)
    a, b = tmp_path / "a", tmp_path / "b"
    shutil.copy(os.path.join(root, ".gitattributes"), a)
    sh("mkdir logs state; echo h > logs/x.csv; echo '{}' > state/s.json; git add -A; git commit -qm i; git push -q origin HEAD", a)
    sh("git clone -q o.git b", tmp_path)
    sh("echo OTHER >> logs/x.csv; git commit -qam o; git push -q", b)
    (a / "logs" / "x.csv").write_text("h\nSESSION\n")
    old_cwd, old_env = os.getcwd(), dict(os.environ)
    try:
        os.chdir(a)
        os.environ.update(env)
        assert session.save()
    finally:
        os.chdir(old_cwd)
        os.environ.clear()
        os.environ.update(old_env)
    sh("git pull -q", b)
    assert sorted((b / "logs" / "x.csv").read_text().split()) == ["OTHER", "SESSION", "h"]


def _flip_broker(fills):
    class B:
        def __init__(self): self.held, self.orders = 3, []
        def equity_and_margin(self): return 10_000.0, True
        def position_shares(self, s): return self.held
        def minute_bars(self, s): return None
        def order(self, s, q):
            self.orders.append(q)
            if self.held * (self.held + q) < 0:
                raise RuntimeError("insufficient qty available")      # what Alpaca does
            if fills:
                self.held += q
    return B()


def _run_flip(monkeypatch, tmp_path, fills):
    import pandas as pd
    from bot import config, intraday_live as L
    monkeypatch.setattr(L, "STATE", str(tmp_path / "s.json"))
    monkeypatch.setattr(config, "STATE_DIR", str(tmp_path)); monkeypatch.setattr(config, "LOG_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DRY_RUN", False)
    monkeypatch.setattr(L.I, "SYMBOLS", ["SPY"]); monkeypatch.setattr(L.I, "to_wide", lambda b: b)
    monkeypatch.setattr(L, "decide", lambda *a: (-2, "short"))
    monkeypatch.setattr(L.time, "sleep", lambda s: None)
    b = _flip_broker(fills)
    return b, L.run(b, pd.Timestamp("2026-12-28 11:01", tz="America/New_York"))


def test_long_to_short_closes_first(monkeypatch, tmp_path):
    b, errors = _run_flip(monkeypatch, tmp_path, True)
    assert errors == 0 and b.orders == [-3, -2] and b.held == -2


def test_flip_does_not_open_until_flat(monkeypatch, tmp_path):
    b, errors = _run_flip(monkeypatch, tmp_path, False)
    assert errors == 1 and b.orders == [-3]


def test_third_flatten_check():
    import pandas as pd
    from bot.session import due
    now = pd.Timestamp("2026-12-28 15:58", tz="America/New_York")
    assert [k for k, t in due(now, True, 2, set()) if t == "intraday"] == ["2026-12-28 flatten3"]


def test_clock_outage_starts_a_fresh_job(monkeypatch):
    import sys
    import types
    import pytest
    from bot import session

    class Client:
        def __init__(self, *a, **k): pass
        def get_clock(self): raise ConnectionError("down")
    monkeypatch.setitem(sys.modules, "alpaca.trading.client", types.SimpleNamespace(TradingClient=Client))
    monkeypatch.setenv("ALPACA_API_KEY", "x"); monkeypatch.setenv("ALPACA_SECRET_KEY", "x")
    monkeypatch.setattr(session.time, "sleep", lambda s: None)
    calls = []
    monkeypatch.setattr(session, "hand_over", lambda: calls.append(1))
    with pytest.raises(SystemExit):
        session.main()
    assert calls == [1]
