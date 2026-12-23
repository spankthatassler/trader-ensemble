"""Entry point.  python -m bot.main stocks|crypto [--offline] [--force]
  stocks : run 5-30 min before the US close; sets each ETF to its IBS-ensemble target
  crypto : run hourly; sets BTC and ETH to their trend-ensemble targets
  --offline : use a fake broker (no keys, no orders) - for testing
  --force   : ignore the stock-job time window (testing only)"""
import csv
import os
import sys
from datetime import datetime, timezone

import pandas as pd

from . import config, data, risk, signals
from .broker import AlpacaBroker, FakeBroker


def log(name, row):
    os.makedirs(config.LOG_DIR, exist_ok=True)
    path = os.path.join(config.LOG_DIR, name)
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(row))
        if new:
            w.writeheader()
        w.writerow(row)


def rebalance(broker, targets, current, allow_buys, crypto, mode, now):
    """targets: {order_symbol: target USD}; current: {position_symbol: USD}. Sells first, then buys."""
    plan = []
    for sym, tgt in targets.items():
        cur = current.get(sym.replace("/", ""), 0.0)
        diff = tgt - cur
        if tgt <= 0 and cur > 0:
            plan.append(("close", sym, cur, tgt, cur))
        elif abs(diff) >= max(config.MIN_TRADE_USD, config.REBALANCE_BAND * max(tgt, cur)):
            plan.append(("buy" if diff > 0 else "sell", sym, abs(diff), tgt, cur))
    plan.sort(key=lambda p: p[0] == "buy")  # sells/closes before buys
    errors = 0
    for side, sym, usd, tgt, cur in plan:
        note = ""
        if side == "buy" and not allow_buys:
            note = "skipped: risk pause"
        elif config.DRY_RUN:
            note = "dry run (not sent)"
        else:
            try:
                {"buy": lambda: broker.buy_usd(sym, usd, crypto),
                 "sell": lambda: broker.sell_usd(sym, usd, crypto),
                 "close": lambda: broker.close(sym)}[side]()
                note = "sent"
            except Exception as e:  # keep going with the other symbols
                errors += 1
                note = f"ERROR {type(e).__name__}: {e}"[:200]
        log("orders.csv", dict(time=now.isoformat(timespec="seconds"), mode=mode, symbol=sym, side=side,
                               usd=round(usd, 2), target_usd=round(tgt, 2), current_usd=round(cur, 2), note=note))
        print(f"{side:5s} {sym:8s} ${usd:9.2f}  (target ${tgt:.2f}, now ${cur:.2f})  {note}")
    if not plan:
        print("No trades needed.")
    return errors


def run(mode, broker, force=False, now=None):
    """Returns the number of errors (the caller exits non-zero so GitHub emails the owner)."""
    now = now or datetime.now(timezone.utc)
    if mode == "stocks" and not force:
        left = broker.minutes_to_close()
        lo, hi = config.STOCK_RUN_WINDOW_MIN
        if left is None or not (lo <= left <= hi):
            print(f"Not in the pre-close window (minutes to close: {left}). Nothing to do.")
            return 0
    acct = broker.account()
    state = risk.load_state()
    allow_buys, flatten, note = risk.check(state, acct.equity, now)
    print(f"[{mode}] equity ${acct.equity:,.2f} | risk: {note} | dry_run={config.DRY_RUN}")
    log("equity.csv", dict(time=now.isoformat(timespec="seconds"), mode=mode, equity=round(acct.equity, 2), risk=note))
    # a halted account that still holds something means an earlier flatten failed: try again
    if flatten or (state.get("halted") and broker.positions_usd()):
        errors = 0
        if not config.DRY_RUN:
            try:
                for r in broker.close_all() or []:
                    if getattr(r, "status", 200) >= 300:
                        errors += 1
                        print(f"  close failed: {getattr(r, 'symbol', '?')} status {r.status}")
            except Exception as e:
                errors += 1
                print(f"  close_all ERROR {type(e).__name__}: {e}")
        risk.save_state(state)
        return errors
    if state.get("halted"):
        risk.save_state(state)
        return 0

    if mode == "stocks":
        slot = acct.equity * config.STOCK_SHARE / len(config.ETFS)
        held = broker.positions_usd()
        today_ny = pd.Timestamp(now).tz_convert("America/New_York").date()
        targets, stale = {}, 0
        for etf in config.ETFS:
            df = data.stock_daily(etf)
            if len(df) == 0 or df.index[-1].date() != today_ny:
                stale += 1
                targets[etf] = held.get(etf, 0.0)   # no fresh bar: leave this ETF alone
                print(f"  {etf}: no bar for {today_ny} yet - left unchanged")
                continue
            frac = signals.stock_target_fraction(df, config.IBS_VARIANTS)
            targets[etf] = slot * frac
            print(f"  {etf}: {frac:.0%} of slot -> ${targets[etf]:.2f}")
        errs = rebalance(broker, targets, held, allow_buys, False, mode, now) + stale
    elif mode == "crypto":
        per_variant = acct.equity * config.CRYPTO_SHARE / config.N_CRYPTO_VARIANTS
        targets = {}
        for coin, variants in config.CRYPTO_VARIANTS.items():
            ds = config.CRYPTO_DATA_SYMBOL[coin]
            n = signals.crypto_long_count(variants, data.crypto_daily_completed(ds, pd.Timestamp(now)),
                                          data.crypto_hourly_completed(ds, pd.Timestamp(now)))
            targets[config.CRYPTO_ORDER_SYMBOL[coin]] = per_variant * n
            print(f"  {coin}: {n}/{len(variants)} variants long -> ${per_variant * n:.2f}")
        errs = rebalance(broker, targets, broker.positions_usd(), allow_buys, True, mode, now)
    else:
        raise SystemExit(f"unknown mode {mode}")
    risk.save_state(state)
    return errs


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args or args[0] not in ("stocks", "crypto"):
        raise SystemExit(__doc__)
    if "--offline" not in args and not (os.environ.get("ALPACA_API_KEY") and os.environ.get("ALPACA_SECRET_KEY")):
        raise SystemExit("Missing ALPACA_API_KEY / ALPACA_SECRET_KEY secrets.")
    b = FakeBroker() if "--offline" in args else AlpacaBroker()   # always the paper account
    if run(args[0], b, force="--force" in args):
        raise SystemExit("One or more problems this run: see the output above and logs/orders.csv")
