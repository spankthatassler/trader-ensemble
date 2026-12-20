"""Thin wrapper around Alpaca. Keys come only from environment variables (GitHub secrets)."""
import os
from dataclasses import dataclass


@dataclass
class Account:
    equity: float
    cash: float


class AlpacaBroker:
    def __init__(self):
        from alpaca.trading.client import TradingClient
        key, secret = os.environ.get("ALPACA_API_KEY"), os.environ.get("ALPACA_SECRET_KEY")
        if not key or not secret:
            raise SystemExit("Missing ALPACA_API_KEY / ALPACA_SECRET_KEY. Add them as GitHub repository secrets.")
        self.client = TradingClient(key, secret, paper=True)   # paper only, hard-coded

    def account(self):
        a = self.client.get_account()
        return Account(equity=float(a.equity), cash=float(a.cash))

    def positions_usd(self):
        """{symbol: market value in USD}. Crypto symbols come back as e.g. 'BTCUSD'."""
        return {p.symbol: float(p.market_value) for p in self.client.get_all_positions()}

    def minutes_to_close(self):
        c = self.client.get_clock()
        if not c.is_open:
            return None
        return (c.next_close - c.timestamp).total_seconds() / 60

    def buy_usd(self, symbol, usd, crypto):
        from alpaca.trading.requests import MarketOrderRequest
        from alpaca.trading.enums import OrderSide, TimeInForce
        req = MarketOrderRequest(symbol=symbol, notional=round(usd, 2), side=OrderSide.BUY,
                                 time_in_force=TimeInForce.GTC if crypto else TimeInForce.DAY)
        return self.client.submit_order(req)

    def sell_usd(self, symbol, usd, crypto):
        from alpaca.trading.requests import MarketOrderRequest
        from alpaca.trading.enums import OrderSide, TimeInForce
        req = MarketOrderRequest(symbol=symbol, notional=round(usd, 2), side=OrderSide.SELL,
                                 time_in_force=TimeInForce.GTC if crypto else TimeInForce.DAY)
        return self.client.submit_order(req)

    def close(self, symbol):
        return self.client.close_position(symbol.replace("/", ""))

    def close_all(self):
        return self.client.close_all_positions(cancel_orders=True)


class FakeBroker:
    """Offline stand-in used by tests and `--offline` runs. Records orders instead of sending them."""
    def __init__(self, equity=1000.0, positions=None, minutes_left=15):
        self.eq, self.pos, self.left, self.orders = equity, dict(positions or {}), minutes_left, []

    def account(self):
        return Account(self.eq, self.eq - sum(self.pos.values()))

    def positions_usd(self):
        return dict(self.pos)

    def minutes_to_close(self):
        return self.left

    def buy_usd(self, s, usd, crypto):
        self.orders.append(("buy", s, round(usd, 2)))

    def sell_usd(self, s, usd, crypto):
        self.orders.append(("sell", s, round(usd, 2)))

    def close(self, s):
        self.orders.append(("close", s, None))

    def close_all(self):
        self.orders.append(("close_all", None, None))
