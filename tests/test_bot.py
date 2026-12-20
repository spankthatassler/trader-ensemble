"""Offline tests: signal logic matches the backtest's reference implementation, risk rules, order planning."""
import os
import sys
import tempfile
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from bot import config, risk, signals  # noqa: E402
from bot.broker import FakeBroker  # noqa: E402
from bot.main import rebalance  # noqa: E402


def fake_ohlc(n=600, seed=0):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.012, n)))
    o = c * np.exp(rng.normal(0, 0.004, n))
    h = np.maximum(o, c) * np.exp(np.abs(rng.normal(0, 0.006, n)))
    lo = np.minimum(o, c) * np.exp(-np.abs(rng.normal(0, 0.006, n)))
    idx = pd.date_range("2020-01-01", periods=n, freq="B")
    return pd.DataFrame({"Open": o, "High": h, "Low": lo, "Close": c}, index=idx)


# ---- reference implementations copied from the backtest (tournament.py / all_positives.py) ----
def ref_ibs(x, lo, ex):
    ibs = ((x.Close - x.Low) / (x.High - x.Low)).values
    ext = (x.Close > x.High.shift(1)).values if ex == "prevhigh" else ibs > 0.8
    p = np.zeros(len(x)); inp = False
    for i in range(len(x)):
        if not inp and ibs[i] < lo: inp = True
        elif inp and ext[i]: inp = False
        p[i] = inp
    return p


def ref_donchian_filter(h, lb):
    up, dn = h.rolling(lb).max().shift(1), h.rolling(lb).min().shift(1)
    sig = pd.Series(np.where(h > up, 1, np.where(h < dn, -1, np.nan)), h.index).ffill().fillna(0).values
    pos = np.zeros(len(sig)); lp = None; ld = 0; cur = 0
    for i, s in enumerate(sig):
        if s != ld and s != 0:
            if lp is not None: cur = s if (h.values[i] - lp) * ld < 0 else 0
            lp, ld = h.values[i], s
        pos[i] = max(cur, 0)
    return pos


@pytest.mark.parametrize("seed", [0, 1, 2])
@pytest.mark.parametrize("lo,ex", config.IBS_VARIANTS)
def test_ibs_matches_backtest(seed, lo, ex):
    x = fake_ohlc(seed=seed)
    assert np.array_equal(signals.ibs_positions(x, lo, ex), ref_ibs(x, lo, ex))


@pytest.mark.parametrize("seed", [0, 3])
def test_hourly_filter_matches_backtest(seed):
    h = fake_ohlc(2000, seed)["Close"]
    assert np.array_equal(signals.hourly_breakout_positions(h, 184, True), ref_donchian_filter(h, 184))


def test_breakout_and_ma_basic():
    c = pd.Series(np.r_[np.linspace(100, 50, 60), np.linspace(50, 150, 60)])
    assert signals.breakout_positions(c, 20, 10)[-1] == 1 and signals.breakout_positions(c, 20, 10)[30] == 0
    assert signals.ma_positions(c, 50)[-1] == 1 and signals.ma_positions(c, 50)[59] == 0


def test_crypto_variant_count():
    assert config.N_CRYPTO_VARIANTS == 12
    assert abs(config.STOCK_SHARE + config.CRYPTO_SHARE - 1) < 1e-9


@pytest.fixture
def tmp_state(monkeypatch):
    d = tempfile.mkdtemp()
    monkeypatch.setattr(config, "STATE_DIR", d)
    monkeypatch.setattr(config, "LOG_DIR", d)
    return d


def test_risk_drawdown_halts(tmp_state):
    s = risk.load_state()
    now = datetime(2027, 1, 4, tzinfo=timezone.utc)
    assert risk.check(s, 1000, now)[0] is True
    allow, flatten, _ = risk.check(s, 840, now)          # -16% from peak
    assert (allow, flatten) == (False, True) and s["halted"]
    assert risk.check(s, 2000, now)[:2] == (False, False)  # stays halted until a human resets


def test_risk_daily_pause(tmp_state):
    s = risk.load_state()
    now = datetime(2027, 1, 4, tzinfo=timezone.utc)
    risk.check(s, 1000, now)
    assert risk.check(s, 955, now)[0] is False           # -4.5% today -> no buys
    assert risk.check(s, 990, datetime(2027, 1, 5, tzinfo=timezone.utc))[0] is True  # new day resets


def test_rebalance_orders(tmp_state, monkeypatch):
    monkeypatch.setattr(config, "DRY_RUN", False)
    b = FakeBroker(positions={"SPY": 50.0, "QQQ": 90.0, "BTCUSD": 10.0})
    now = datetime(2027, 1, 4, tzinfo=timezone.utc)
    rebalance(b, {"SPY": 0.0, "QQQ": 93.0, "IWM": 80.0}, b.positions_usd(), True, False, "stocks", now)
    assert ("close", "SPY", None) in b.orders           # exit
    assert not any(o[1] == "QQQ" for o in b.orders)     # within band -> no trade
    assert ("buy", "IWM", 80.0) in b.orders              # entry
    assert b.orders.index(("close", "SPY", None)) < b.orders.index(("buy", "IWM", 80.0))  # sell first
    b2 = FakeBroker(positions={"BTCUSD": 10.0})
    rebalance(b2, {"BTC/USD": 60.0}, b2.positions_usd(), False, True, "crypto", now)
    assert b2.orders == []                               # buys blocked by risk pause


def test_dry_run_sends_nothing(tmp_state, monkeypatch):
    monkeypatch.setattr(config, "DRY_RUN", True)
    b = FakeBroker()
    rebalance(b, {"SPY": 100.0}, {}, True, False, "stocks", datetime(2027, 1, 4, tzinfo=timezone.utc))
    assert b.orders == []
    assert os.path.exists(os.path.join(tmp_state, "orders.csv"))
