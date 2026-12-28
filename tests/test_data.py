import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from bot import data as D  # noqa: E402

NOW = pd.Timestamp("2026-12-27 00:34", tz="UTC")


def bars(end, n=100, name="Close"):
    i = pd.date_range(end=end, periods=n, freq="h", tz="UTC")
    return pd.DataFrame({name: range(n)}, index=i, dtype=float)


def test_stale_yahoo_is_topped_up(monkeypatch):
    monkeypatch.setattr(D.yf, "download", lambda *a, **k: bars("2026-12-26 19:00"))
    monkeypatch.setattr(D, "_alpaca_hourly", lambda s, start: bars("2026-12-27 00:00")["Close"])
    h = D.crypto_hourly_completed("BTC-USD", NOW)
    assert h.index[-1] == pd.Timestamp("2026-12-26 23:00", tz="UTC")     # unfinished hour dropped
    assert h.index.is_unique and h.index.is_monotonic_increasing and len(h) == 104


def test_fresh_yahoo_does_not_call_backup(monkeypatch):
    monkeypatch.setattr(D.yf, "download", lambda *a, **k: bars("2026-12-27 00:00"))
    monkeypatch.setattr(D, "_alpaca_hourly", lambda *a: 1 / 0)
    assert len(D.crypto_hourly_completed("BTC-USD", NOW)) == 99


def test_yahoo_down_uses_backup_and_both_down_returns_empty(monkeypatch):
    def boom(*a, **k):
        raise ConnectionError
    monkeypatch.setattr(D.yf, "download", boom)
    monkeypatch.setattr(D, "_alpaca_hourly", lambda s, start: bars("2026-12-27 00:00")["Close"])
    assert len(D.crypto_hourly_completed("BTC-USD", NOW)) == 99
    monkeypatch.setattr(D, "_alpaca_hourly", boom)
    assert len(D.crypto_hourly_completed("BTC-USD", NOW)) == 0
