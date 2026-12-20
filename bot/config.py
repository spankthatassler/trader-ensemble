"""All settings in one place. Strategy settings match the backtest that was validated on 2023-2026 data."""
import os

# ---- capital split ----
STOCK_SHARE = 0.75   # 75% of equity for the IBS stock ensemble
CRYPTO_SHARE = 0.25  # 25% for the crypto trend ensemble

# ---- stock leg: IBS reversal on 8 ETFs, 6 variants averaged ----
ETFS = ["SPY", "QQQ", "DIA", "IWM", "XLK", "SMH", "IBB", "FXI"]
IBS_VARIANTS = [  # (entry when IBS below, exit rule)
    (0.10, "prevhigh"), (0.10, "ibs>0.8"),
    (0.15, "prevhigh"), (0.15, "ibs>0.8"),
    (0.20, "prevhigh"), (0.20, "ibs>0.8"),
]

# ---- crypto leg: 12 trend variants, each gets 1/12 of the crypto share ----
# kinds: ("ma", days) | ("breakout", entry_days, exit_days) | ("hourly", lookback_hours, use_filter)
CRYPTO_VARIANTS = {
    "BTC": [("ma", 20), ("ma", 50), ("ma", 100),
            ("breakout", 20, 10), ("breakout", 55, 20),
            ("hourly", 120, False), ("hourly", 120, True), ("hourly", 184, False), ("hourly", 184, True)],
    "ETH": [("ma", 50), ("breakout", 20, 10), ("hourly", 184, True)],
}
N_CRYPTO_VARIANTS = sum(len(v) for v in CRYPTO_VARIANTS.values())  # 12
CRYPTO_ORDER_SYMBOL = {"BTC": "BTC/USD", "ETH": "ETH/USD"}
CRYPTO_DATA_SYMBOL = {"BTC": "BTC-USD", "ETH": "ETH-USD"}

# ---- execution ----
MIN_TRADE_USD = 5.0          # ignore rebalances smaller than this
REBALANCE_BAND = 0.10        # ...or smaller than 10% of the target position
STOCK_RUN_WINDOW_MIN = (5, 45)  # stock job acts only when 5-45 minutes remain before the close
# (GitHub's scheduler can start late, so the stock job is scheduled several times; reruns are harmless
#  because positions already at target fall inside the rebalance band and nothing is traded twice.)

# ---- risk (circuit breakers, independent of the strategy) ----
MAX_DRAWDOWN_HALT = 0.15     # equity 15% below its peak -> flatten everything and halt until a human resets
DAILY_LOSS_PAUSE = 0.04      # equity down 4% since the day's first run -> no new buys today

# ---- environment ----
DRY_RUN = os.getenv("DRY_RUN", "true").lower() != "false"   # default SAFE: log orders, don't send
PAPER = os.getenv("ALPACA_PAPER", "true").lower() != "false"  # default paper account
STATE_DIR = os.getenv("STATE_DIR", "state")
LOG_DIR = os.getenv("LOG_DIR", "logs")
