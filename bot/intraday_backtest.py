"""Backtest the aggressive SPY intraday bot on Alpaca's free 1-minute history (2016 onward).
Run by the 'intraday-backtest' GitHub workflow (needs ALPACA_INTRADAY_KEY / ALPACA_INTRADAY_SECRET).
Writes results/intraday_backtest.md. Train = 2016-2022, test = 2023-now (never used to choose anything)."""
import os
from datetime import datetime

import pandas as pd

from . import intraday as I


def download(start="2016-01-01", symbol=None):
    from alpaca.data.historical import StockHistoricalDataClient
    from alpaca.data.requests import StockBarsRequest
    from alpaca.data.timeframe import TimeFrame
    from alpaca.data.enums import DataFeed
    c = StockHistoricalDataClient(os.environ["ALPACA_INTRADAY_KEY"], os.environ["ALPACA_INTRADAY_SECRET"])
    frames = []
    for y in range(int(start[:4]), datetime.utcnow().year + 1):
        req = StockBarsRequest(symbol_or_symbols=symbol or I.SYMBOL, timeframe=TimeFrame.Minute,
                               start=datetime(y, 1, 1), end=min(datetime(y + 1, 1, 1), datetime.utcnow() - pd.Timedelta(minutes=20)),
                               feed=DataFeed.SIP)
        df = c.get_stock_bars(req).df
        if len(df):
            frames.append(df.reset_index(level=0, drop=True))
        print(symbol or I.SYMBOL, y, len(df))
    df = pd.concat(frames)
    df.index = df.index.tz_convert("America/New_York")
    return df.between_time("09:30", "15:59")


def main():
    syms = os.environ.get("INTRADAY_SYMBOLS", "SPY,QQQ,IWM,DIA").split(",")
    lines = ["# Aggressive intraday momentum - backtest on 1-minute SIP data", "",
             f"Costs: ${I.COST_PER_SHARE:.4f}/share each way. Max leverage {I.MAX_LEVERAGE}x, vol target {I.TARGET_DAILY_VOL:.0%}/day. "
             "Train = 2016-2022, TEST = 2023-now.", "",
             "| Symbol / version | Period | CAGR | Sharpe | Max drop | Days up | Weeks up | Avg week | Worst week | Worst day |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    daily = {}
    def row(name, r, per, a, b):
        s = I.stats(r[a:b])
        lines.append(f"| {name} | {per} | {s['CAGR']:+.1%} | {s['Sharpe']:.2f} | {s['maxDD']:.1%} | {s['days_up']:.0%} | "
                     f"{s['weeks_up']:.0%} | {s['avg_week']:+.2%} | {s['worst_week']:+.1%} | {s['worst_day']:+.1%} |")
    for sym in syms:
        w = I.to_wide(download(symbol=sym))
        r = I.backtest(w); r.index = pd.to_datetime(r.index); daily[sym] = r
        bh = w["close"]["15:59"].pct_change(); bh.index = pd.to_datetime(bh.index)
        for per, a, b in [("2016-2022", "2016", "2022"), ("2023-now TEST", "2023", None)]:
            row(f"{sym} long/short", r, per, a, b)
            row(f"{sym} buy & hold", bh, per, a, b)
    D = pd.DataFrame(daily).fillna(0)
    combo = D.mean(axis=1)   # equal capital in each symbol's bot
    for per, a, b in [("2016-2022", "2016", "2022"), ("2023-now TEST", "2023", None)]:
        row("**COMBINED (equal split)**", combo, per, a, b)
    lines += ["", "Daily-return correlation between symbols:", "", D.corr().round(2).to_markdown()]
    os.makedirs("results", exist_ok=True)
    D.to_csv("results/intraday_daily_returns.csv")
    with open("results/intraday_backtest.md", "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
