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


def _alpaca_hourly(symbol, start):
    """Backup hourly crypto closes from Alpaca (free, no keys needed)."""
    from alpaca.data.historical import CryptoHistoricalDataClient
    from alpaca.data.requests import CryptoBarsRequest
    from alpaca.data.timeframe import TimeFrame
    sym = symbol.replace("-", "/")
    req = CryptoBarsRequest(symbol_or_symbols=sym, timeframe=TimeFrame.Hour, start=start.to_pydatetime())
    h = CryptoHistoricalDataClient().get_crypto_bars(req).df.loc[sym]["close"]
    h.index = pd.to_datetime(h.index, utc=True)
    return h.rename("Close")


def crypto_hourly_completed(symbol, now_utc, period="60d"):
    """Completed hourly closes only (the current unfinished hour is dropped).
    If Yahoo is down or more than 2 hours behind, the missing hours come from Alpaca."""
    try:
        h = _clean(yf.download(symbol, period=period, interval="1h", auto_adjust=True, progress=False))["Close"]
        h.index = pd.to_datetime(h.index, utc=True)
    except Exception as e:
        print(f"  {symbol}: Yahoo failed ({type(e).__name__})")
        h = pd.Series(dtype=float, name="Close", index=pd.DatetimeIndex([], tz="UTC"))
    h = h[h.index + pd.Timedelta(hours=1) <= now_utc]
    if len(h) == 0 or now_utc - h.index[-1] > pd.Timedelta(hours=3):   # last bar's START; 3h = 2h behind
        start = h.index[-1] + pd.Timedelta(hours=1) if len(h) else now_utc - pd.Timedelta(days=int(period.rstrip("d")))
        try:
            extra = _alpaca_hourly(symbol, start)
            extra = extra[(extra.index >= start) & (extra.index + pd.Timedelta(hours=1) <= now_utc)]
            print(f"  {symbol}: Yahoo is behind, added {len(extra)} hourly prices from Alpaca")
            h = pd.concat([h, extra]) if len(h) else extra
        except Exception as e:   # BTCBot then refuses to trade on stale data
            print(f"  {symbol}: Alpaca backup failed too ({type(e).__name__})")
    return h
