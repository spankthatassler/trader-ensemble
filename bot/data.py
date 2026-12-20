"""Market data from Yahoo Finance (same source as the backtest for stocks)."""
import pandas as pd
import yfinance as yf


def _clean(df):
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    return df.dropna(subset=["Close"])


def stock_daily(symbol, period="2y"):
    """Daily bars. During market hours the last row is today's bar so far, which the bot uses as
    the stand-in for today's close (the stock job runs 5-30 minutes before the close)."""
    return _clean(yf.download(symbol, period=period, interval="1d", auto_adjust=True, progress=False))


def crypto_daily_completed(symbol, now_utc, period="2y"):
    """Completed UTC daily closes only (today's unfinished day is dropped)."""
    d = _clean(yf.download(symbol, period=period, interval="1d", auto_adjust=True, progress=False))["Close"]
    d.index = pd.to_datetime(d.index).tz_localize("UTC") if d.index.tz is None else d.index.tz_convert("UTC")
    return d[d.index < now_utc.normalize()]


def crypto_hourly_completed(symbol, now_utc, period="60d"):
    """Completed hourly closes only (the current unfinished hour is dropped)."""
    h = _clean(yf.download(symbol, period=period, interval="1h", auto_adjust=True, progress=False))["Close"]
    h.index = h.index.tz_convert("UTC")
    return h[h.index + pd.Timedelta(hours=1) <= now_utc]
