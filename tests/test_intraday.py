"""Offline tests for the aggressive intraday bot using synthetic minute data."""
import os
import sys
import tempfile

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from bot import config  # noqa: E402
from bot import intraday as I  # noqa: E402
from bot import intraday_live as L  # noqa: E402


def synth_minutes(days=40, seed=0, trend_day=None):
    rng = np.random.default_rng(seed)
    idx, px = [], 400.0
    rows = []
    for d in pd.bdate_range("2026-01-05", periods=days):
        mins = pd.date_range(f"{d.date()} 09:30", f"{d.date()} 15:59", freq="1min", tz=I.__dict__.get("NY", "America/New_York"))
        drift = 0.0004 if (trend_day is not None and d == pd.bdate_range("2026-01-05", periods=days)[trend_day]) else 0
        for t in mins:
            o = px
            px = px * np.exp(rng.normal(drift, 0.0006))
            rows.append((t, o, max(o, px) * 1.0002, min(o, px) * 0.9998, px, rng.integers(1000, 5000)))
    df = pd.DataFrame(rows, columns=["t", "open", "high", "low", "close", "volume"]).set_index("t")
    return df


def test_bands_use_only_past_days():
    w = I.to_wide(synth_minutes())
    ub, lb, _ = I.noise_bands(w)
    assert ub.iloc[:I.LOOKBACK_DAYS].isna().all().all()      # no bands before 14 days of history
    assert (ub.iloc[-1].dropna() > lb.iloc[-1].dropna()).all()


def test_backtest_runs_and_is_flat_overnight():
    w = I.to_wide(synth_minutes(60, 1))
    r = I.backtest(w)
    assert len(r) == 60 and r.iloc[:I.LOOKBACK_DAYS + 1].abs().max() == 0
    assert np.isfinite(r).all()


def test_trend_day_goes_long():
    w = I.to_wide(synth_minutes(40, 2, trend_day=39))
    ub, lb, vwap = I.noise_bands(w)
    day = w["close"].index[-1]
    px = w["close"].loc[day, "15:29"]
    assert I.signal_at(px, ub.loc[day, "15:29"], lb.loc[day, "15:29"], vwap.loc[day, "15:29"]) == 1


def test_leverage_capped():
    w = I.to_wide(synth_minutes(40, 3))
    assert I.daily_leverage(w).max() <= I.MAX_LEVERAGE


class FakeAlpaca:
    def __init__(self, bars, equity=10_000, margin=True, held=0):
        self.bars, self.eq, self.m, self.held, self.orders = bars, equity, margin, held, []

    def equity_and_margin(self): return self.eq, self.m
    def position_shares(self, sym): return self.held
    def minute_bars(self, sym, days=25): return self.bars
    def order(self, sym, q): self.orders.append(q)


@pytest.fixture
def tmp(monkeypatch):
    d = tempfile.mkdtemp()
    monkeypatch.setattr(config, "STATE_DIR", d); monkeypatch.setattr(config, "LOG_DIR", d)
    monkeypatch.setattr(L, "STATE", os.path.join(d, "intraday.json"))
    monkeypatch.setattr(config, "DRY_RUN", False)
    return d


def test_live_flattens_at_end_of_day(tmp):
    bars = synth_minutes(40, 4)
    b = FakeAlpaca(bars, held=50)
    L.run(b, now=pd.Timestamp(f"{bars.index[-1].date()} 15:50", tz="America/New_York"))
    assert b.orders == [-50, -50]   # both SPY and QQQ flattened


def test_live_long_only_without_margin(tmp):
    bars = synth_minutes(40, 5)
    b = FakeAlpaca(bars, equity=1000, margin=False)
    t, _ = L.decide(I.to_wide(bars), pd.Timestamp(f"{bars.index[-1].date()} 12:05", tz="America/New_York"), 1000, False)
    assert t is None or t >= 0


def test_daily_loss_stop(tmp):
    bars = synth_minutes(40, 6)
    now = pd.Timestamp(f"{bars.index[-1].date()} 11:02", tz="America/New_York")
    b = FakeAlpaca(bars, equity=10_000, held=0)
    L.run(b, now=now)
    b2 = FakeAlpaca(bars, equity=9_400, held=30)        # -6% the same day
    L.run(b2, now=now + pd.Timedelta(minutes=30))
    assert b2.orders == [-30, -30]


def test_live_skips_when_no_bars_for_today(tmp):
    bars = synth_minutes(40, 7)
    next_day = bars.index[-1].normalize() + pd.Timedelta(days=1)
    t, note = L.decide(I.to_wide(bars), pd.Timestamp(f"{next_day.date()} 11:02", tz="America/New_York"), 10_000, True)
    assert t is None and "no bars for today" in note


def test_live_does_nothing_when_market_closed(tmp):
    bars = synth_minutes(40, 8)
    b = FakeAlpaca(bars, held=50)
    b.is_open = lambda: False
    assert L.run(b, now=pd.Timestamp(f"{bars.index[-1].date()} 15:50", tz="America/New_York")) == 0
    assert b.orders == []
