from types import SimpleNamespace as N

from bot.health import account_problems


def acct(**k):
    return N(**{**dict(status="ACTIVE", trading_blocked=False, account_blocked=False, equity="5000", shorting_enabled=True), **k})


def test_healthy_account():
    assert account_problems("A", acct(), True) == []


def test_catches_the_2000_dollar_lockout():
    assert "2,000" in account_problems("A", acct(equity="1997.39"), True)[0]
    assert account_problems("S", acct(equity="1004", shorting_enabled=False), False) == []


def test_catches_blocked_and_no_shorting():
    assert len(account_problems("A", acct(trading_blocked=True, shorting_enabled=False), True)) == 2


def test_leverage_never_exceeds_what_the_account_allows(monkeypatch):
    import pandas as pd
    from bot import intraday_live as L
    day = pd.Timestamp("2026-12-28")
    cols = ["10:59"]
    f = lambda v: pd.DataFrame([[v]], index=[day], columns=cols)
    monkeypatch.setattr(L.I, "noise_bands", lambda w: (f(99.0), f(90.0), f(95.0)))
    monkeypatch.setattr(L.I, "daily_leverage", lambda w: pd.Series([4.0], index=[day]))
    now = pd.Timestamp("2026-12-28 11:01", tz="America/New_York")
    w = {"close": f(100.0)}
    assert L.decide(w, now, 5000, True)[0] == 200                 # 4x with no limit
    assert L.decide(w, now, 5000, True, 1.9)[0] == 95             # held to 1.9x
    assert L.decide(w, now, 5000, False, 1.9)[0] == 50            # under $2,000: still 1x
