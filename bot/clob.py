from __future__ import annotations

from dataclasses import dataclass

from bot.http import HttpClient
from bot.markets import Outcome, UpDownMarket


@dataclass
class Quote:
    up_buy: float
    down_buy: float
    up_sell: float
    down_sell: float

    @property
    def pair_cost(self) -> float:
        return self.up_buy + self.down_buy

    @property
    def pair_edge(self) -> float:
        return 1.0 - self.pair_cost


class ClobClient:
    def __init__(self, http: HttpClient, clob_host: str):
        self.http = http
        self.clob_host = clob_host.rstrip("/")

    def _price(self, token_id: str, side: str) -> float:
        url = f"{self.clob_host}/price?token_id={token_id}&side={side}"
        data = self.http.get_json(url)
        return float(data["price"])

    def quote(self, market: UpDownMarket) -> Quote:
        return Quote(
            up_buy=self._price(market.up_token, "buy"),
            down_buy=self._price(market.down_token, "buy"),
            up_sell=self._price(market.up_token, "sell"),
            down_sell=self._price(market.down_token, "sell"),
        )

    def buy_price(self, market: UpDownMarket, outcome: Outcome) -> float:
        token = market.up_token if outcome == "Up" else market.down_token
        return self._price(token, "buy")
