"""Circuit breakers. They work independently of the strategy and always win."""
import json
import os
from datetime import datetime, timezone

from . import config


def _path():
    return os.path.join(config.STATE_DIR, "state.json")


def load_state():
    try:
        with open(_path()) as f:
            return json.load(f)
    except FileNotFoundError:
        return {"peak_equity": None, "halted": False, "halt_reason": "", "day": None, "day_start_equity": None}


def save_state(s):
    os.makedirs(config.STATE_DIR, exist_ok=True)
    with open(_path(), "w") as f:
        json.dump(s, f, indent=2)


def check(state, equity, now=None):
    """Updates the state and returns (allow_buys, must_flatten, note)."""
    now = now or datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    if state.get("halted"):
        return False, False, f"HALTED ({state.get('halt_reason')}). Set halted=false in state/state.json to resume."
    if state.get("peak_equity") is None or equity > state["peak_equity"]:
        state["peak_equity"] = equity
    if state.get("day") != today:
        state["day"], state["day_start_equity"] = today, equity
    dd = equity / state["peak_equity"] - 1
    if dd <= -config.MAX_DRAWDOWN_HALT:
        state["halted"] = True
        state["halt_reason"] = f"equity {dd:.1%} below peak on {today}"
        return False, True, "Max drawdown hit: flattening and halting."
    day_chg = equity / state["day_start_equity"] - 1
    if day_chg <= -config.DAILY_LOSS_PAUSE:
        return False, False, f"Down {day_chg:.1%} today: no new buys until tomorrow."
    return True, False, "ok"
