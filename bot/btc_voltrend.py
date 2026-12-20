"""Bot #3: volatility-scaled BTC trend.  python -m bot.btc_voltrend
Rule (tested on 2018-19, 2020-23 and 2024-26; better risk-adjusted in all three):
  * ON/OFF: hourly Donchian breakout on 184 hourly closes with the 'last signal lost' filter (long-only).
  * SIZE:   min(1, 30% / BTC's realized volatility over the last 720 hours), rounded to 10% steps.
  Target BTC holding = account equity x ON/OFF x SIZE. Checked every hour.
Runs on its own Alpaca paper account (secrets ALPACA_BTC_KEY / ALPACA_BTC_SECRET). DRY_RUN=true by default."""
import json
import os
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from . import config, data, signals
from .main import log

TARGET_VOL = 0.30
VOL_HOURS = 720
LOOKBACK = 184
MAX_DRAWDOWN_HALT = 0.25      # backtest worst drop was ~-16%; -25% means something is broken
STATE = os.path.join(config.STATE_DIR, "btc_voltrend.json")
ORDER_SYMBOL, POS_SYMBOL, DATA_SYMBOL = "BTC/USD", "BTCUSD", "BTC-USD"


def vol_scale(hourly_close):
    rv = hourly_close.pct_change().rolling(VOL_HOURS).std() * np.sqrt(8760)
    sc = (TARGET_VOL / rv).clip(upper=1.0).fillna(0)
    return (sc * 10).round() / 10


def target_fraction(hourly_close):
    """Fraction of equity to hold in BTC right now (uses completed bars only)."""
    on = signals.hourly_breakout_positions(hourly_close, LOOKBACK, True)[-1]
    return float(on * vol_scale(hourly_close).iloc[-1]), int(on), float(vol_scale(hourly_close).iloc[-1])


def _state():
    try:
        return json.load(open(STATE))
    except FileNotFoundError:
        return {"peak": None, "halted": False}


def run(broker, now=None):
    now = now or datetime.now(timezone.utc)
    acct = broker.account()
    st = _state()
    st["peak"] = max(st["peak"] or acct.equity, acct.equity)
    if st["halted"] or acct.equity / st["peak"] - 1 <= -MAX_DRAWDOWN_HALT:
        st["halted"] = True
        frac, on, sc, note = 0.0, 0, 0.0, "HALTED (25% drop from peak). Set halted=false in state/btc_voltrend.json to resume."
    else:
        h = data.crypto_hourly_completed(DATA_SYMBOL, pd.Timestamp(now), period="700d")
        if len(h) < VOL_HOURS + LOOKBACK + 24 or pd.Timestamp(now) - h.index[-1] > pd.Timedelta(hours=4):
            raise SystemExit(f"BTC data too short or stale ({len(h)} bars, last {h.index[-1] if len(h) else None}): no trade this hour")
        frac, on, sc = target_fraction(h)
        note = f"trend {'ON' if on else 'OFF'}, size {sc:.0%}"
    target = acct.equity * frac
    cur = broker.positions_usd().get(POS_SYMBOL, 0.0)
    print(f"[btc-voltrend] equity ${acct.equity:,.2f} | {note} -> target ${target:,.2f}, holding ${cur:,.2f} | dry_run={config.DRY_RUN}")
    log("btc_equity.csv", dict(time=now.isoformat(timespec="seconds"), equity=round(acct.equity, 2), trend_on=on,
                               size=sc, target_usd=round(target, 2), current_usd=round(cur, 2)))
    diff = target - cur
    side = None
    if target <= 0 and cur > 1:
        side = "close"
    elif abs(diff) >= max(config.MIN_TRADE_USD, config.REBALANCE_BAND * max(target, cur)):
        side = "buy" if diff > 0 else "sell"
    if side:
        status = "dry run (not sent)"
        if not config.DRY_RUN:
            try:
                {"buy": lambda: broker.buy_usd(ORDER_SYMBOL, abs(diff), True),
                 "sell": lambda: broker.sell_usd(ORDER_SYMBOL, abs(diff), True),
                 "close": lambda: broker.close(ORDER_SYMBOL)}[side]()
                status = "sent"
            except Exception as e:
                st["error"] = True
                status = f"ERROR {type(e).__name__}: {e}"[:200]
        log("btc_orders.csv", dict(time=now.isoformat(timespec="seconds"), side=side, usd=round(abs(diff), 2),
                                   target_usd=round(target, 2), current_usd=round(cur, 2), note=note, status=status))
        print(f"  {side} ${abs(diff):,.2f} BTC ({status})")
    failed = st.pop("error", False)
    os.makedirs(config.STATE_DIR, exist_ok=True)
    json.dump(st, open(STATE, "w"), indent=2)
    return int(failed)


if __name__ == "__main__":
    key, sec = os.environ.get("ALPACA_BTC_KEY"), os.environ.get("ALPACA_BTC_SECRET")
    if not (key and sec):
        raise SystemExit("Missing ALPACA_BTC_KEY / ALPACA_BTC_SECRET secrets.")
    os.environ["ALPACA_API_KEY"], os.environ["ALPACA_SECRET_KEY"] = key, sec   # reuse the broker wrapper
    from .broker import AlpacaBroker
    if run(AlpacaBroker()):
        raise SystemExit("BTC order failed: see logs/btc_orders.csv")
