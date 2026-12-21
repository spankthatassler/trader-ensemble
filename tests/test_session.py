import pandas as pd
from bot.session import due


def ts(t, d="2026-12-22"):
    return pd.Timestamp(f"{d} {t}", tz="America/New_York")


def replay(close, d="2026-12-22", start="09:30"):
    """Step through a day minute by minute and record when each task first runs."""
    done, ran, now, end = set(), {}, ts(start, d), ts(close, d)
    while now < end:
        for k, task in due(now, True, (end - now).total_seconds() / 60, done):
            done.add(k); ran[k] = now.strftime("%H:%M")
        now += pd.Timedelta(minutes=1)
    return ran


def test_full_day():
    r = replay("16:00")
    assert sum(" intraday " in k for k in r) == 12           # 10:00 ... 15:30
    assert r["2026-12-22 intraday 10:00"] == "10:01"
    assert r["2026-12-22 stocks"] == "15:35"
    assert r["2026-12-22 flatten1"] == "15:47" and r["2026-12-22 flatten2"] == "15:54"


def test_half_day_flattens_before_early_close():
    r = replay("13:00", "2026-12-24")
    assert r["2026-12-24 flatten1"] == "12:47" and r["2026-12-24 stocks"] == "12:35"
    assert not any(k.endswith(("13:00", "15:30")) for k in r)


def test_late_start_catches_up():
    r = replay("16:00", start="15:41")
    assert r["2026-12-22 intraday 15:30"] == "15:41" and r["2026-12-22 stocks"] == "15:41"


def test_only_crypto_before_open():
    assert [t for _, t in due(ts("05:10"), False, None, set())] == ["crypto", "btc"]
    assert due(ts("05:03"), False, None, set()) == []


def test_intraday_flat_near_early_close(monkeypatch, tmp_path):
    from bot import config, intraday_live as L
    monkeypatch.setattr(L, "STATE", str(tmp_path / "s.json"))
    monkeypatch.setattr(config, "STATE_DIR", str(tmp_path)); monkeypatch.setattr(config, "LOG_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DRY_RUN", False)
    orders = []

    class B:
        def equity_and_margin(self): return 2000.0, True
        def position_shares(self, s): return 5
        def minutes_to_close(self): return 13
        def order(self, s, q): orders.append((s, q))
    assert L.run(B(), ts("12:47", "2026-12-24")) == 0
    assert orders and all(q == -5 for _, q in orders)
