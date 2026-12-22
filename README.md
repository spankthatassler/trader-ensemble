# Trader Ensemble (paper trading)

A rules-only trading bot. No AI makes trade decisions; Claude wrote and tested the rules once.

## What it trades

| Leg | Share of account | Rules | Runs |
|---|---|---|---|
| Stocks | 75% | **IBS reversal** on SPY, QQQ, DIA, IWM, XLK, SMH, IBB, FXI. Buy an ETF that closes near the bottom of its daily range, sell on a bounce. 6 slightly different settings are averaged, so each ETF's slot is 0–100% invested. | Weekdays, ~15–45 min before the close |
| Crypto | 25% | **Trend following** on BTC and ETH: 12 variants (moving-average, daily breakout, hourly breakout). Each variant controls 1/12 of the crypto money. | Every hour |

### Why this mix
* ~110 strategies tested. Every same-day (day-trading) rule lost money after costs. These two families held up.
* Picked by a rule set on 2018–2022 data only ("keep families whose every variant works"), then checked on 2023–2026, which it never saw.
* Averaging many variants beat the single best-looking setting: the "best" one ranked 429th of 816 on unseen data.

### What to expect (backtest 2023–2026, after costs; not a guarantee)
| | |
|---|---|
| Yearly return | ~+16% (≈ +13% with double costs) |
| Weeks up | ~56% |
| Average week | ~+0.3% (≈ $3 per $1,000) |
| Worst week | ~−6% |
| Worst drop from peak | ~−11% |

## Safety
* **Paper account only** (`ALPACA_PAPER=true` is hard-set in the workflow).
* **Dry run by default.** Orders are only logged until you set the repository variable `DRY_RUN` to `false`.
* **Circuit breakers:** down 4% in a day → no new buys that day; down 15% from peak → sell everything and stop. To restart after a halt, edit `state/state.json` and set `"halted": false`, but first read why it halted.
* API keys live only in GitHub secrets. Never paste them in chat or in code.

## Setup (about 15 minutes)
1. **GitHub:** create a new repository (public repos get free unlimited GitHub Actions; keys stay hidden in secrets) (e.g. `trader-ensemble`) and upload every file from this folder, keeping the folders (`bot/`, `tests/`, `.github/workflows/`).
2. **Alpaca:** in your **paper** account, reset the balance to the amount you'd really start with (e.g. $1,000), then generate API keys.
3. **Secrets:** repo → Settings → Secrets and variables → Actions → *New repository secret*: `ALPACA_API_KEY` and `ALPACA_SECRET_KEY`. Type them in yourself.
4. **Variable:** same page, *Variables* tab → `DRY_RUN` = `true`.
5. **Actions tab:** enable workflows. Run **tests** once (should be green). Run **trade** manually with mode `crypto` and read the log.
6. After ~1 week of dry-run logs that look sensible, set `DRY_RUN` to `false`. Paper orders start.
7. Every Saturday, `REPORT.md` updates with weekly results vs holding 75% SPY / 25% BTC.

## Rules for yourself (decide now, per Kevin Davey)
* Paper trade **3 months** before any real money.
* Go live only if paper results are in the backtest's range (weeks up ~50–60%, drop not worse than ~−15%).
* Withdraw at most **monthly**, and only profit above the previous peak.
* If the live account ever falls 15% from peak, stop and review. Don't override the bot mid-stream.

## Aggressive day-trading bot (separate, experimental)
`bot/intraday.py`: SPY + QQQ intraday momentum from *Beat the Market* (Zarattini, Aziz & Barbon 2024), half the account each. Trades several
times a day at up to **4x leverage**, long or short, and is flat every night. It's the only day-trading strategy with
independent out-of-sample proof (unleveraged replication 2016–2026: ~+4–6%/yr, −8 to −12% worst drop). Leverage
multiplies gains *and* losses. Its own stops: −5% in a day → flat until tomorrow, −30% from peak → halt.

1. Open a **second Alpaca paper account** (Alpaca allows several) and set its balance to **$2,000 or more**. Below
   $2,000 there's no margin, so the bot runs long-only at 1x.
2. Add its keys as secrets `ALPACA_INTRADAY_KEY` and `ALPACA_INTRADAY_SECRET`.
3. Actions → **intraday-backtest** → Run. After ~10–20 min, `results/intraday_backtest.md` shows 2016–2022 vs 2023–now.
4. Only if the 2023–now numbers hold up: the **intraday-aggressive** workflow trades on schedule. It's dry-run until you
   set the variable `INTRADAY_DRY_RUN` to `false`.

## Bot #3: volatility-scaled BTC trend (separate account)
`bot/btc_voltrend.py`: holds BTC only when the hourly breakout trend is on, and shrinks the position when BTC gets
volatile (targets 30% yearly volatility, so it usually holds 20–60% of the account in BTC). Checked every hour.
Out of 1,000+ variants tested, this was the one new idea that improved results in all three periods.

| Period (Alpaca fees) | Yearly return | Worst drop |
|---|---|---|
| 2018–2019 (extra hold-out) | +43% | −13% |
| 2020–2023 | +40% | −19% |
| 2024–2026 (unseen) | +18% | −17% |
| BTC buy & hold 2024–2026 | +12% | −56% |

Setup: third Alpaca paper account (e.g. $1,000), secrets `ALPACA_BTC_KEY` and `ALPACA_BTC_SECRET`. Dry-run until the
variable `BTC_DRY_RUN` is set to `false`. Stops itself after a 25% drop from peak.

## The full build (backtest, after costs)
50% main bot + 50% intraday SPY+QQQ bot (separate accounts). The two are uncorrelated (daily correlation −0.03), so they smooth each other.

| 2023–now (not used to choose anything) | Main bot alone | Intraday alone | **Full build 50/50** |
|---|---|---|---|
| Yearly return | +16% | +21% | **+19%** |
| Worst drop from peak | −11% | −14% | **−5%** |
| Weeks up | 56% | 53% | **59%** |
| Months up | 60% | 58% | **77%** |
| Worst week | −5.8% | −3.8% | **−2.8%** |

Mix chosen on 2018–2022 data only. IWM and DIA versions were tested and dropped for weak 2016–2022 results.

## How it stays on time
GitHub skips many scheduled starts, so `market-session.yml` needs only one start between midnight ET and the close. It then
runs all three bots on its own clock until the close (`bot/session.py`). It retries failures 3 times before emailing.
`trade` and `btc-voltrend` cover crypto on nights and weekends, and start the session if it is missing.

## Files
`bot/config.py` settings · `bot/signals.py` strategy rules (pure, tested) · `bot/data.py` prices (Yahoo Finance) · `bot/broker.py` Alpaca orders · `bot/risk.py` circuit breakers · `bot/main.py` entry point · `bot/report.py` weekly report · `tests/` offline tests

Run locally without keys: `python -m bot.main crypto --offline` (fake broker, no orders).

GitHub Actions usage: roughly 800–900 minutes/month (private repos get 2,000 free).
