"""Weekly report: writes REPORT.md from logs/equity.csv and compares with simply holding 75% SPY / 25% BTC."""
import os

import pandas as pd
import yfinance as yf

from . import config


def main():
    path = os.path.join(config.LOG_DIR, "equity.csv")
    if not os.path.exists(path):
        print("No equity log yet.")
        return
    eq = pd.read_csv(path, parse_dates=["time"]).set_index("time")["equity"]
    eq.index = pd.to_datetime(eq.index, utc=True)
    weekly = eq.resample("W-FRI").last().dropna()
    wret = weekly.pct_change().dropna()
    start = eq.index[0]
    try:
        spy = yf.download("SPY", start=start.date(), progress=False, auto_adjust=True)["Close"].squeeze()
        btc = yf.download("BTC-USD", start=start.date(), progress=False, auto_adjust=True)["Close"].squeeze()
        bench = 0.75 * (spy.iloc[-1] / spy.iloc[0] - 1) + 0.25 * (btc.iloc[-1] / btc.iloc[0] - 1)
    except Exception:
        bench = float("nan")
    total = eq.iloc[-1] / eq.iloc[0] - 1
    dd = (eq / eq.cummax() - 1).min()
    lines = ["# Paper trading report", "",
             f"Started {start:%Y-%m-%d} at ${eq.iloc[0]:,.2f}. Now ${eq.iloc[-1]:,.2f} ({total:+.2%}).", "",
             f"Holding 75% SPY / 25% BTC over the same dates: {bench:+.2%}", "",
             f"Worst drop from peak: {dd:.2%}. Weeks up: {(wret > 0).mean():.0%} of {len(wret)}.", "",
             "Backtest expectation (2023-2026, after costs): ~56% of weeks up, ~+0.3% average week, worst drop ~11%.", "",
             "| Week ending | Equity | Change |", "|---|---|---|"]
    for d, v in weekly.items():
        r = wret.get(d)
        lines.append(f"| {d:%Y-%m-%d} | ${v:,.2f} | {'' if r is None else f'{r:+.2%}'} |")
    with open("REPORT.md", "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
