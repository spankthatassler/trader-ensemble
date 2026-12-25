"""Live runner for the aggressive SPY intraday bot.  python -m bot.intraday_live [--offline]
Scheduled every 30 min in market hours. Acts at decision times 10:00-15:30 ET, flattens from 15:45 ET.
Uses its own Alpaca paper account (ALPACA_INTRADAY_KEY / ALPACA_INTRADAY_SECRET). DRY_RUN=true by default."""
import json
import os
import sys
import time
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from . import config
from . import intraday as I
from .main import log

NY = "America/New_York"
DAILY_LOSS_STOP = 0.05     # down 5% today -> flat for the rest of the day
MAX_DRAWDOWN_HALT = 0.30   # down 30% from peak -> flat and halted until a human resets
STATE = os.path.join(config.STATE_DIR, "intraday.json")


def _state():
    try:
        return json.load(open(STATE))
    except FileNotFoundError:
        return {"peak": None, "halted": False, "day": None, "day_start": None}


def _save(s):
    os.makedirs(config.STATE_DIR, exist_ok=True)
    json.dump(s, open(STATE, "w"), indent=2)


class Alpaca:
    def __init__(self):
        from alpaca.trading.client import TradingClient
        from alpaca.data.historical import StockHistoricalDataClient
        k, s = os.environ.get("ALPACA_INTRADAY_KEY"), os.environ.get("ALPACA_INTRADAY_SECRET")
        if not k or not s:
            raise SystemExit("Missing ALPACA_INTRADAY_KEY / ALPACA_INTRADAY_SECRET secrets (use a separate paper account).")
        self.t = TradingClient(k, s, paper=True)
        self.d = StockHistoricalDataClient(k, s)

    def equity_and_margin(self):
        a = self.t.get_account()
        self.max_leverage = float(a.multiplier or 1) * 0.95      # what this account allows, with room for price moves
        return float(a.equity), bool(getattr(a, "shorting_enabled", False)) and float(a.equity) >= 2000

    def position_shares(self, symbol):
        # One list call: an API error raises instead of being mistaken for "no position".
        return sum(float(p.qty) for p in self.t.get_all_positions() if p.symbol == symbol)

    def is_open(self):
        return bool(self.t.get_clock().is_open)

    def minutes_to_close(self):
        c = self.t.get_clock()
        return (c.next_close - c.timestamp).total_seconds() / 60 if c.is_open else None

    def cancel_open(self, symbol):
        """Cancel any unfilled orders for this symbol so orders never stack up."""
        from alpaca.trading.requests import GetOrdersRequest
        from alpaca.trading.enums import QueryOrderStatus
        for o in self.t.get_orders(GetOrdersRequest(status=QueryOrderStatus.OPEN, symbols=[symbol])):
            self.t.cancel_order_by_id(o.id)

    def minute_bars(self, symbol, days=40):
        from alpaca.data.requests import StockBarsRequest
        from alpaca.data.timeframe import TimeFrame
        from alpaca.data.enums import DataFeed
        req = StockBarsRequest(symbol_or_symbols=symbol, timeframe=TimeFrame.Minute,
                               start=datetime.utcnow() - timedelta(days=days), feed=DataFeed.IEX)
        df = self.d.get_stock_bars(req).df.reset_index(level=0, drop=True)
        df.index = df.index.tz_convert(NY)
        return df.between_time("09:30", "15:59")

    def order(self, symbol, qty):
        from alpaca.trading.requests import MarketOrderRequest
        from alpaca.trading.enums import OrderSide, TimeInForce
        side = OrderSide.BUY if qty > 0 else OrderSide.SELL
        return self.t.submit_order(MarketOrderRequest(symbol=symbol, qty=abs(int(qty)), side=side, time_in_force=TimeInForce.DAY))


def wait_flat(broker, symbol, tries=20, pause=1.0):
    """True once the position is really gone. Alpaca rejects a single order that goes from long to short."""
    for _ in range(tries):
        if broker.position_shares(symbol) == 0:
            return True
        time.sleep(pause)
    return False


def decide(w, now_ny, equity, margin_ok, max_lev=None):  # equity = this symbol's share of the account
    """Returns (target_shares, note) using only data up to the last completed minute."""
    hm = now_ny.strftime("%H:%M")
    if hm >= "15:45":
        return 0, "end of day: flat"
    times = [t for t in I.DECISION_TIMES if t <= hm]
    if not times:
        return None, "before 10:00: nothing to do"
    t = times[-1]
    if (pd.Timestamp(f"2000-01-01 {hm}") - pd.Timestamp(f"2000-01-01 {t}")).seconds > 20 * 60:
        return None, f"not near a decision time ({t})"
    ub, lb, vwap = I.noise_bands(w)
    lev = I.daily_leverage(w)
    day = w["close"].index[-1]
    if day.date() != now_ny.date():
        return None, f"no bars for today yet (latest {day.date()}): skipping"
    sig_min = (pd.Timestamp(f"2000-01-01 {t}") - pd.Timedelta(minutes=1)).strftime("%H:%M")
    px = w["close"].loc[day, sig_min]
    if np.isnan(ub.loc[day, sig_min]) or np.isnan(lev.loc[day]):
        return None, "not enough history"
    s = I.signal_at(px, ub.loc[day, sig_min], lb.loc[day, sig_min], vwap.loc[day, sig_min])
    if not margin_ok:
        s = max(s, 0)
    lev_today = lev.loc[day] if margin_ok else min(lev.loc[day], 1.0)
    if margin_ok and max_lev:
        lev_today = min(lev_today, max_lev)          # Alpaca rejects orders beyond the account's limit
    return int(np.floor(equity * lev_today / px)) * s, f"{t}: price {px:.2f} band [{lb.loc[day, sig_min]:.2f}, {ub.loc[day, sig_min]:.2f}] vwap {vwap.loc[day, sig_min]:.2f} -> signal {s:+d}, leverage {lev_today:.2f}x"


def run(broker, now=None):
    """Returns the number of errors (the caller exits non-zero so GitHub emails the owner)."""
    now = (now or pd.Timestamp.now(tz=NY)).tz_convert(NY)
    if not getattr(broker, "is_open", lambda: True)():
        print(f"[intraday] {now:%Y-%m-%d %H:%M} market closed: nothing to do")
        return 0
    errors = 0
    equity, margin_ok = broker.equity_and_margin()
    st = _state()
    today = now.strftime("%Y-%m-%d")
    if st["peak"] is None or equity > st["peak"]:
        st["peak"] = equity
    if st["day"] != today:
        st["day"], st["day_start"] = today, equity
    stop_note = None
    if st["halted"] or equity / st["peak"] - 1 <= -MAX_DRAWDOWN_HALT:
        st["halted"] = True
        stop_note = "HALTED: 30% drawdown. Set halted=false in state/intraday.json to resume."
    elif equity / st["day_start"] - 1 <= -DAILY_LOSS_STOP:
        stop_note = "daily loss stop hit: flat for the rest of the day"
    left = getattr(broker, "minutes_to_close", lambda: None)()
    if stop_note is None and left is not None and left <= 15:   # also covers early-close days (1:00 pm ET)
        stop_note = "end of day: flat"
    share = equity / len(I.SYMBOLS)
    for sym in I.SYMBOLS:
        held = broker.position_shares(sym)
        if stop_note:
            target, note = 0, stop_note
        else:
            target, note = decide(I.to_wide(broker.minute_bars(sym)), now, share, margin_ok, getattr(broker, "max_leverage", None))
        print(f"[intraday {sym}] {now:%Y-%m-%d %H:%M} equity ${equity:,.2f} held {held:+.0f} sh | {note}")
        if target is not None and int(target) != int(held):
            delta = int(target) - int(held)
            status = "dry run (not sent)"
            if not config.DRY_RUN:
                try:
                    getattr(broker, "cancel_open", lambda s: None)(sym)
                    if held * target < 0:        # long <-> short: close first, then open the other side
                        broker.order(sym, -int(held))
                        if not wait_flat(broker, sym):
                            raise RuntimeError("close not filled yet: other side not opened")
                        broker.order(sym, int(target))
                    else:
                        broker.order(sym, delta)
                    status = "sent"
                except Exception as e:
                    errors += 1
                    status = f"ERROR {type(e).__name__}: {e}"[:200]
            log("intraday_orders.csv", dict(time=now.isoformat(timespec="minutes"), symbol=sym, held=held, target=target,
                                            order=delta, equity=round(equity, 2), note=note, status=status))
            print(f"  {sym}: order {delta:+d} shares -> target {target:+d}  ({status})")
    _save(st)
    return errors


if __name__ == "__main__":
    if "--offline" in sys.argv:
        raise SystemExit("Offline mode: run the tests (tests/test_intraday.py) instead.")
    if not (os.environ.get("ALPACA_INTRADAY_KEY") and os.environ.get("ALPACA_INTRADAY_SECRET")):
        raise SystemExit("Missing ALPACA_INTRADAY_KEY / ALPACA_INTRADAY_SECRET secrets.")
    if run(Alpaca()):
        raise SystemExit("One or more orders failed: see logs/intraday_orders.csv")
