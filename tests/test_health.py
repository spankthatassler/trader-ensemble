from types import SimpleNamespace as N

from bot.health import account_problems


def acct(**k):
    return N(**{**dict(status="ACTIVE", trading_blocked=False, account_blocked=False, equity="5000", shorting_enabled=True), **k})


def test_healthy_account():
    assert account_problems("A", acct(), True) == []


def test_catches_the_2000_dollar_lockout():
    assert "2,000" in account_problems("A", acct(equity="1997.39"), True)[0]
    assert account_problems("S", acct(equity="1004", shorting_enabled=False), False) == []


def test_catches_blocked_and_no_shorting():
    assert len(account_problems("A", acct(trading_blocked=True, shorting_enabled=False), True)) == 2
