"""One long job that runs all three bots through the trading day.  python -m bot.session
GitHub skips or delays most scheduled starts, so timing must not depend on them: any single start between 4:00 am ET
and the close is enough. This process then keeps its own clock, and hands over to a fresh job before GitHub's 6 h limit."""
import os
import subprocess
import sys
import time

import pandas as pd

from . import intraday as I
from .alert import alert

NY = "America/New_York"
HANDOVER_MIN = 320      # start a successor after this long (GitHub kills jobs at 360)
MAX_TRIES = 3


def due(now, is_open, minutes_left, done):
    """[(key, task)] to run right now. Pure function: `now` is New York time, minutes_left is None when closed."""
    day, out = now.strftime("%Y-%m-%d"), []
    if is_open and minutes_left is not None:
        if minutes_left <= 13:
            out.append((f"{day} flatten1", "intraday"))
            if minutes_left <= 6:
                out = [(f"{day} flatten2", "intraday")]
            if minutes_left <= 3:                # last check: sends nothing if already flat
                out = [(f"{day} flatten3", "intraday")]
        elif minutes_left > 15:
            for t in I.DECISION_TIMES:
                late = (now - pd.Timestamp(f"{day} {t}", tz=NY)).total_seconds() / 60
                if 1 <= late <= 19:
                    out.append((f"{day} intraday {t}", "intraday"))
        if 5.5 <= minutes_left <= 25:
            out.append((f"{day} stocks", "stocks"))
    if now.minute >= 5:
        out += [(f"{day} {now.hour} crypto", "crypto"), (f"{day} {now.hour} btc", "btc")]
    if now.hour in (8, 9):                       # once each market morning, after any trading tasks
        out.append((f"{day} health", "health"))
    return [(k, t) for k, t in out if k not in done]


COMMANDS = {"stocks": ["bot.main", "stocks"], "crypto": ["bot.main", "crypto"],
            "btc": ["bot.btc_voltrend"], "intraday": ["bot.intraday_live"],
            "health": ["bot.health"]}
DRY = {"stocks": "MAIN_DRY_RUN", "crypto": "MAIN_DRY_RUN", "btc": "BTC_DRY_RUN", "intraday": "INTRADAY_DRY_RUN"}


def run_task(task):
    env = dict(os.environ, DRY_RUN=os.environ.get(DRY.get(task, "")) or "false")
    try:
        return subprocess.run([sys.executable, "-m", *COMMANDS[task]], env=env, timeout=240).returncode == 0
    except subprocess.TimeoutExpired:
        print(f"{task} timed out")
        return False


def save():
    """Commit logs and state. A failed push is retried after the next task."""
    sh = ("git add -A logs state; git diff --cached --quiet || git commit -qm 'bot: session'; "
          "for i in 1 2 3; do if git pull -q --rebase -X theirs; then git push -q && exit 0; "
          "else git rebase --abort 2>/dev/null; fi; sleep $((i*3)); done; exit 1")
    ok = subprocess.run(["bash", "-c", sh]).returncode == 0
    if not ok:
        print("could not push logs/state yet")
    return ok


def hand_over():
    subprocess.run(["gh", "api", "-X", "POST",
                    f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/workflows/market-session.yml/dispatches",
                    "-f", "ref=main", "-f", "inputs[chained]=true"], check=True)


def main():
    from alpaca.trading.client import TradingClient
    client = TradingClient(os.environ["ALPACA_API_KEY"], os.environ["ALPACA_SECRET_KEY"], paper=True)
    start, done, tries, failed, saved, clock_errors = time.time(), set(), {}, [], True, 0
    alerted = False
    while True:
        try:
            c = client.get_clock()
            clock_errors = 0
        except Exception as e:                       # brief Alpaca outage: keep waiting
            clock_errors += 1
            print(f"clock error {type(e).__name__}")
            if clock_errors >= 15:
                hand_over()                      # a fresh job keeps trying, so open positions are not abandoned
                raise SystemExit("Alpaca unreachable for 15 minutes: started a fresh job")
            time.sleep(60)
            continue
        now = pd.Timestamp(c.timestamp).tz_convert(NY)
        left = (c.next_close - c.timestamp).total_seconds() / 60 if c.is_open else None
        if not c.is_open and pd.Timestamp(c.next_open).tz_convert(NY).date() != now.date():
            print(f"{now:%Y-%m-%d %H:%M} ET: no more market today. Finished.")
            break
        for key, task in due(now, c.is_open, left, done):
            print(f"--- {now:%H:%M} ET {key}", flush=True)
            if run_task(task):
                done.add(key)
            else:
                tries[key] = tries.get(key, 0) + 1
                if tries[key] >= MAX_TRIES:
                    done.add(key)
                    failed.append(key)
                    if not alerted or task in ("health", "intraday"):
                        alerted = alert(f"`{key}` failed {MAX_TRIES} times.") or alerted
            saved = False
        if not saved:
            saved = save()
        if (time.time() - start) / 60 >= HANDOVER_MIN and (left is None or left > 30):
            hand_over()
            print("Handed over to a fresh job.")
            break
        time.sleep(45)
    if not saved and not save():
        failed.append("saving logs")
    failed += [k for k in tries if k not in done]   # ran out of time before MAX_TRIES
    if failed:
        raise SystemExit("Never succeeded: " + ", ".join(failed))


if __name__ == "__main__":
    main()
