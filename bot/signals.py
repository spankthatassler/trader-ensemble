"""Pure signal logic. No network, no broker. Every function returns positions (1 = long, 0 = flat)
for each bar, computed only from data up to and including that bar, exactly as in the backtest."""
import numpy as np
import pandas as pd


def state_machine(enter, exit_):
    """Go long on the first `enter`, stay long until the first `exit_`, repeat."""
    enter, exit_ = np.asarray(enter, bool), np.asarray(exit_, bool)
    pos = np.zeros(len(enter))
    inp = False
    for i in range(len(enter)):
        if not inp and enter[i]:
            inp = True
        elif inp and exit_[i]:
            inp = False
        pos[i] = inp
    return pos


def ibs(df):
    rng = (df["High"] - df["Low"]).replace(0, np.nan)
    return ((df["Close"] - df["Low"]) / rng).values


def ibs_positions(df, entry, exit_rule):
    """IBS reversal: buy when the bar closes in the bottom `entry` of its range.
    Exit when close > previous high ('prevhigh') or when IBS > 0.8 ('ibs>0.8')."""
    v = ibs(df)
    enter = np.nan_to_num(v, nan=1.0) < entry
    if exit_rule == "prevhigh":
        ext = (df["Close"] > df["High"].shift(1)).values
    elif exit_rule == "ibs>0.8":
        ext = np.nan_to_num(v, nan=0.0) > 0.8
    else:
        raise ValueError(exit_rule)
    return state_machine(enter, ext)


def ma_positions(close, days):
    return (close > close.rolling(days).mean()).values.astype(float)


def breakout_positions(close, entry_days, exit_days):
    hi = close.rolling(entry_days).max().shift(1)
    lo = close.rolling(exit_days).min().shift(1)
    return state_machine((close > hi).values, (close < lo).values)


def hourly_breakout_positions(close, lookback, use_filter):
    """Donchian on hourly closes (neurotrader / FreqTrade-FR). Optional filter: only take a new
    long signal if the previous opposite (hypothetical) signal would have lost money. Long-only."""
    up = close.rolling(lookback).max().shift(1)
    dn = close.rolling(lookback).min().shift(1)
    sig = pd.Series(np.where(close > up, 1, np.where(close < dn, -1, np.nan)), close.index).ffill().fillna(0).values
    if not use_filter:
        return np.clip(sig, 0, None)
    px = close.values
    pos = np.zeros(len(sig))
    last_px, last_dir, cur = None, 0, 0
    for i, s in enumerate(sig):
        if s != last_dir and s != 0:
            if last_px is not None:
                cur = s if (px[i] - last_px) * last_dir < 0 else 0
            last_px, last_dir = px[i], s
        pos[i] = max(cur, 0)
    return pos


def crypto_variant_positions(kind, daily_close, hourly_close):
    """Returns the position series for one crypto variant (daily index for daily kinds, hourly for hourly)."""
    if kind[0] == "ma":
        return ma_positions(daily_close, kind[1])
    if kind[0] == "breakout":
        return breakout_positions(daily_close, kind[1], kind[2])
    if kind[0] == "hourly":
        return hourly_breakout_positions(hourly_close, kind[1], kind[2])
    raise ValueError(kind)


def stock_target_fraction(df, variants):
    """Fraction (0..1) of this ETF's slot to hold after today's close = share of IBS variants that are long."""
    return float(np.mean([ibs_positions(df, e, x)[-1] for e, x in variants]))


def crypto_long_count(variants, daily_close, hourly_close):
    """How many of this coin's variants are long right now (using completed bars only)."""
    return int(sum(crypto_variant_positions(k, daily_close, hourly_close)[-1] for k in variants))
