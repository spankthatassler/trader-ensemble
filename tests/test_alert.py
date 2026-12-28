import types

import pandas as pd
import pytest

from bot import alert as A
from bot import session


def test_health_runs_once_each_market_morning():
    now = pd.Timestamp("2026-12-29 08:10", tz="America/New_York")
    keys = [t for _, t in session.due(now, False, None, set())]
    assert keys[-1] == "health"
    assert "health" not in [t for _, t in session.due(now, False, None, {"2026-12-29 health"})]
    assert "health" not in [t for _, t in session.due(now.replace(hour=12), True, 240, set())]


def test_alert_tags_owner_and_never_raises(monkeypatch):
    calls = []
    monkeypatch.setenv("GITHUB_REPOSITORY", "someone/repo")
    monkeypatch.setattr(A.subprocess, "run", lambda c, **k: calls.append(c))
    assert A.alert("x failed") and any("@someone x failed" in p for p in calls[0])

    def boom(*a, **k): raise OSError("no gh")
    monkeypatch.setattr(A.subprocess, "run", boom)
    assert A.alert("x") is False


def test_a_task_that_keeps_failing_alerts(monkeypatch):
    t0 = pd.Timestamp("2026-12-29 08:10", tz="America/New_York")
    tick = {"n": 0}

    class Client:
        def __init__(self, *a, **k): pass

        def get_clock(self):
            tick["n"] += 1
            over = tick["n"] > 5
            now = t0 + pd.Timedelta(minutes=tick["n"])
            nxt = t0.replace(hour=9, minute=30) + pd.Timedelta(days=1 if over else 0)
            return types.SimpleNamespace(timestamp=now, is_open=False, next_open=nxt, next_close=nxt)
    import sys
    monkeypatch.setitem(sys.modules, "alpaca.trading.client", types.SimpleNamespace(TradingClient=Client))
    monkeypatch.setenv("ALPACA_API_KEY", "x"); monkeypatch.setenv("ALPACA_SECRET_KEY", "x")
    monkeypatch.setattr(session.time, "sleep", lambda s: None)
    monkeypatch.setattr(session, "save", lambda: True)
    monkeypatch.setattr(session, "run_task", lambda t: t != "health")
    sent = []
    monkeypatch.setattr(session, "alert", lambda m: sent.append(m) or True)
    with pytest.raises(SystemExit):
        session.main()
    assert len(sent) == 1 and "health" in sent[0]
