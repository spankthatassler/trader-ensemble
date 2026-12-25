"""Checks that all three bots can really trade.  python -m bot.health [--orders]
Logs into each paper account, checks equity, permissions and price data, and exits non-zero on any problem so GitHub
emails the owner. --orders also places one order per account at a price that cannot fill, then cancels it."""
import os
import sys

import pandas as pd

BOTS = [("SafeBot", "ALPACA_API_KEY", "ALPACA_SECRET_KEY"),
        ("AggressiveBot", "ALPACA_INTRADAY_KEY", "ALPACA_INTRADAY_SECRET"),
        ("BTCBot", "ALPACA_BTC_KEY", "ALPACA_BTC_SECRET")]


def account_problems(name, a, need_short):
    """Problems with one account. `a` is Alpaca's account object."""
    out = []
    if str(getattr(a.status, "value", a.status)).upper() != "ACTIVE":
        out.append(f"account status is {a.status}")
    if a.trading_blocked or a.account_blocked:
        out.append("trading is blocked")
    if need_short and float(a.equity) < 2000:
        out.append(f"equity ${float(a.equity):,.2f} is under the $2,000 needed to short or use leverage")
    elif need_short and not a.shorting_enabled:
        out.append("shorting is turned off")
    return [f"{name}: {p}" for p in out]


def order_test(client, name, crypto, short, price):
    """Place one order that cannot fill, then cancel it."""
    from alpaca.trading.enums import OrderSide, TimeInForce
    from alpaca.trading.requests import LimitOrderRequest
    if crypto:
        req = LimitOrderRequest(symbol="BTC/USD", qty=0.001, side=OrderSide.BUY, limit_price=round(price * .5), time_in_force=TimeInForce.GTC)
    elif short:
        req = LimitOrderRequest(symbol="SPY", qty=1, side=OrderSide.SELL, limit_price=round(price * 1.5), time_in_force=TimeInForce.DAY)
    else:
        req = LimitOrderRequest(symbol="SPY", qty=1, side=OrderSide.BUY, limit_price=round(price * .5), time_in_force=TimeInForce.DAY)
    o = client.submit_order(req)
    client.cancel_order_by_id(o.id)
    print(f"  {name}: test {'short' if short else 'buy'} order accepted, then canceled")


def main(orders=False):
    from alpaca.trading.client import TradingClient
    from . import data, intraday as I
    from .intraday_live import Alpaca, decide
    problems, seen = [], {}
    spy = btc = None

    def check(label, f):
        try:
            return f()
        except Exception as e:
            problems.append(f"{label}: {type(e).__name__}: {e}"[:300])

    now = pd.Timestamp.now(tz="UTC")
    d = check("SPY daily prices", lambda: data.stock_daily("SPY", "1mo"))
    if d is not None and len(d):
        spy = float(d["Close"].iloc[-1])
    h = check("BTC hourly prices", lambda: data.crypto_hourly_completed("BTC-USD", now))
    if h is not None and len(h):
        btc = float(h.iloc[-1])
        if now - h.index[-1] > pd.Timedelta(hours=4):
            problems.append(f"BTC prices are stale (last {h.index[-1]})")
    if spy is None or btc is None:
        problems.append("missing SPY or BTC prices")
    for name, k, s in BOTS:
        key, sec = os.environ.get(k), os.environ.get(s)
        if not (key and sec):
            problems.append(f"{name}: secret {k} or {s} is missing")
            continue
        client = TradingClient(key.strip(), sec.strip(), paper=True)
        a = check(f"{name} login", client.get_account)
        if a is None:
            continue
        if a.account_number in seen:
            problems.append(f"{name} and {seen[a.account_number]} are using the SAME account")
        seen[a.account_number] = name
        aggressive = name == "AggressiveBot"
        problems += account_problems(name, a, aggressive)
        pos = check(f"{name} positions", client.get_all_positions) or []
        print(f"{name}: login ok, equity ${float(a.equity):,.2f}, multiplier {a.multiplier}x, shorting {a.shorting_enabled}, "
              f"holding {', '.join(f'{p.symbol} ${float(p.market_value):,.2f}' for p in pos) or 'nothing'}")
        if key != key.strip() or sec != sec.strip():
            problems.append(f"{name}: a secret has a space or line break in it")
        if aggressive:
            def replay():
                b = Alpaca()
                eq, margin = b.equity_and_margin()
                for sym in I.SYMBOLS:
                    w = I.to_wide(b.minute_bars(sym))
                    t = w["close"].index[-1].strftime("%Y-%m-%d") + " 11:01"
                    target, note = decide(w, pd.Timestamp(t, tz="America/New_York"), eq / len(I.SYMBOLS), margin, b.max_leverage)
                    print(f"  {name} rehearsal {sym} at {t}: target {target} shares | {note}")
                    if target is None:
                        raise RuntimeError(f"{sym}: no decision ({note})")
            check(f"{name} rehearsal", replay)
        if orders and spy and btc:
            check(f"{name} order test", lambda: order_test(client, name, name == "BTCBot", aggressive, btc if name == "BTCBot" else spy))
    print("\nPROBLEMS:\n  " + "\n  ".join(problems) if problems else "\nAll three bots can trade.")
    return problems


if __name__ == "__main__":
    if main("--orders" in sys.argv):
        raise SystemExit("Health check found problems: see above")
