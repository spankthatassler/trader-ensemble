"""AGGRESSIVE day-trading bot: SPY intraday momentum ("Beat the Market", Zarattini, Aziz & Barbon 2024).

Every 30 minutes (10:00 ... 15:30 ET):
  * Noise area for this time of day = average absolute move from the open at this minute over the last 14 days.
  * Upper band = max(today's open, yesterday's close) * (1 + noise); lower band = min(open, prev close) * (1 - noise).
  * Long while price > max(upper band, VWAP); short while price < min(lower band, VWAP); otherwise flat.
  * Size = equity * min(MAX_LEVERAGE, TARGET_DAILY_VOL / SPY's 14-day daily volatility)  (the paper's aggressive sizing).
  * Everything is closed before 4:00 pm. No positions overnight.
Runs on its OWN Alpaca paper account (secrets ALPACA_INTRADAY_KEY / ALPACA_INTRADAY_SECRET).
"""
import numpy as np
import pandas as pd

SYMBOL = "SPY"
SYMBOLS = ["SPY", "QQQ"]   # chosen on 2016-2022 only: SPY & QQQ Sharpe > 1 there; IWM & DIA < 0.5 (dropped)
LOOKBACK_DAYS = 14
MAX_LEVERAGE = 4.0          # paper's maximum; Alpaca allows up to 4x intraday on margin accounts
TARGET_DAILY_VOL = 0.02     # paper's volatility target
DECISION_TIMES = [f"{h:02d}:{m:02d}" for h in range(10, 16) for m in (0, 30)]  # 10:00 ... 15:30
COST_PER_SHARE = 0.0035 + 0.001   # conservative: commission-like fee + slippage (Alpaca charges no commission)


def to_wide(min_bars):
    """min_bars: DataFrame indexed by NY-time timestamps with open/high/low/close/volume (1-minute, 09:30-15:59).
    Returns dict of days x minute tables."""
    df = min_bars.copy()
    df["day"] = df.index.normalize().tz_localize(None) if df.index.tz is not None else df.index.normalize()
    df["hm"] = df.index.strftime("%H:%M")
    tp = (df["high"] + df["low"] + df["close"]) / 3
    df["pv"] = tp * df["volume"]
    w = {c: df.pivot_table(index="day", columns="hm", values=c, aggfunc="last") for c in ["open", "close", "volume", "pv"]}
    keep = w["close"].columns[(w["close"].columns >= "09:30") & (w["close"].columns <= "15:59")]
    w = {k: v[keep].sort_index().ffill(axis=1) for k, v in w.items()}
    return w


def noise_bands(w):
    day_open = w["open"]["09:30"]
    prev_close = w["close"]["15:59"].shift(1)
    move = (w["close"].div(day_open, axis=0) - 1).abs()
    sigma = move.rolling(LOOKBACK_DAYS).mean().shift(1)          # past days only
    up_ref = np.maximum(day_open, prev_close)
    lo_ref = np.minimum(day_open, prev_close)
    ub = (1 + sigma).mul(up_ref, axis=0)
    lb = (1 - sigma).mul(lo_ref, axis=0)
    vwap = w["pv"].cumsum(axis=1) / w["volume"].cumsum(axis=1).replace(0, np.nan)
    return ub, lb, vwap


def daily_leverage(w):
    daily_ret = w["close"]["15:59"].pct_change()
    vol = daily_ret.rolling(LOOKBACK_DAYS).std().shift(1)
    return (TARGET_DAILY_VOL / vol).clip(upper=MAX_LEVERAGE).fillna(0)


def signal_at(price, ub, lb, vwap):
    if price > max(ub, vwap):
        return 1
    if price < min(lb, vwap):
        return -1
    return 0


def backtest(w, start_equity=10_000.0, cost_per_share=COST_PER_SHARE, long_only=False):
    """Day-by-day simulation, decisions on the bar before each decision time, fills at that bar's close."""
    ub, lb, vwap = noise_bands(w)
    lev = daily_leverage(w)
    eq = start_equity
    out = {}
    times = [t for t in DECISION_TIMES if t in w["close"].columns]
    for day in w["close"].index:
        if pd.isna(ub.loc[day].get(times[0], np.nan)) or lev.loc[day] <= 0:
            out[day] = 0.0
            continue
        pos_sh, start = 0.0, eq
        last_px = None
        for t in times:
            sig_minute = (pd.Timestamp(f"2000-01-01 {t}") - pd.Timedelta(minutes=1)).strftime("%H:%M")
            px = w["close"].loc[day, sig_minute]
            s = signal_at(px, ub.loc[day, sig_minute], lb.loc[day, sig_minute], vwap.loc[day, sig_minute])
            if long_only:
                s = max(s, 0)
            if last_px is not None:
                eq += pos_sh * (px - last_px)
            target_sh = np.floor(eq * lev.loc[day] / px) * s
            eq -= abs(target_sh - pos_sh) * cost_per_share
            pos_sh, last_px = target_sh, px
        close_px = w["close"].loc[day, "15:59"]
        if last_px is not None:
            eq += pos_sh * (close_px - last_px)
            eq -= abs(pos_sh) * cost_per_share
        out[day] = eq / start - 1
    return pd.Series(out)


def stats(r):
    r = r.dropna()
    eq = (1 + r).cumprod()
    wk = (1 + r).resample("W-FRI").prod() - 1
    return dict(years=len(r) / 252, CAGR=eq.iloc[-1] ** (252 / len(r)) - 1,
                Sharpe=r.mean() / r.std() * np.sqrt(252) if r.std() > 0 else 0,
                maxDD=(eq / eq.cummax() - 1).min(), days_up=(r > 0).mean(),
                weeks_up=(wk > 0).mean(), avg_week=wk.mean(), worst_week=wk.min(), worst_day=r.min())
