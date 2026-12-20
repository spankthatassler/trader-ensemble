import os
import sys
import tempfile

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from bot import btc_voltrend as B, config  # noqa: E402
from bot.broker import FakeBroker  # noqa: E402


def hourly(n=3000, vol=0.006, drift=0.0, seed=0):
    rng = np.random.default_rng(seed)
    return pd.Series(30000 * np.exp(np.cumsum(rng.normal(drift, vol, n))),
                     index=pd.date_range("2025-01-01", periods=n, freq="h", tz="UTC"))


def test_scale_shrinks_when_volatile():
    calm, wild = hourly(vol=0.002), hourly(vol=0.012)
    assert B.vol_scale(calm).iloc[-1] == 1.0
    assert B.vol_scale(wild).iloc[-1] < 0.5
    assert set(np.round(B.vol_scale(wild).dropna().unique() * 10) % 1) <= {0.0}   # 10% steps


def test_target_zero_in_downtrend():
    frac, on, _ = B.target_fraction(hourly(drift=-0.001))
    assert on == 0 and frac == 0


def test_run_buys_and_halts(monkeypatch):
    d = tempfile.mkdtemp()
    monkeypatch.setattr(config, "STATE_DIR", d); monkeypatch.setattr(config, "LOG_DIR", d)
    monkeypatch.setattr(B, "STATE", os.path.join(d, "s.json")); monkeypatch.setattr(config, "DRY_RUN", False)
    monkeypatch.setattr(B.data, "crypto_hourly_completed", lambda *a, **k: hourly())
    monkeypatch.setattr(B, "target_fraction", lambda h: (0.6, 1, 0.6))   # trend ON, 60% size
    now = hourly().index[-1].to_pydatetime() + pd.Timedelta(hours=1)
    b = FakeBroker(equity=1000)
    B.run(b, now=now)
    assert b.orders == [("buy", "BTC/USD", 600.0)]
    b2 = FakeBroker(equity=700, positions={"BTCUSD": 600})   # -30% from the 1000 peak
    B.run(b2, now=now)
    assert b2.orders == [("close", "BTC/USD", None)]


def test_stale_data_refuses_to_trade(monkeypatch):
    import pytest
    monkeypatch.setattr(B.data, "crypto_hourly_completed", lambda *a, **k: hourly())
    b = FakeBroker(equity=1000)
    with pytest.raises(SystemExit):
        B.run(b, now=hourly().index[-1].to_pydatetime() + pd.Timedelta(days=2))
    assert b.orders == []
