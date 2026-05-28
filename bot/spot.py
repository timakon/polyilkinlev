from __future__ import annotations

import time
from dataclasses import dataclass, field

from bot.http import HttpClient

BINANCE_SYMBOL = {"btc": "BTCUSDT", "eth": "ETHUSDT", "sol": "SOLUSDT"}


@dataclass
class SpotState:
    price: float
    window_open_price: float | None = None
    updated_at: float = field(default_factory=time.time)


class SpotFeed:
    """Binance spot as a Chainlink proxy for paper trading."""

    def __init__(self, http: HttpClient):
        self.http = http
        self._state: dict[str, SpotState] = {}

    def fetch(self, asset: str) -> float:
        symbol = BINANCE_SYMBOL.get(asset)
        if not symbol:
            raise ValueError(f"unsupported asset: {asset}")
        url = f"https://api.binance.com/api/v3/ticker/price?symbol={symbol}"
        data = self.http.get_json(url)
        price = float(data["price"])
        st = self._state.setdefault(asset, SpotState(price=price))
        st.price = price
        st.updated_at = time.time()
        return price

    def bind_window(self, asset: str, window_start: int) -> None:
        st = self._state.setdefault(asset, SpotState(price=self.fetch(asset)))
        if st.window_open_price is None or int(st.updated_at) < window_start:
            st.window_open_price = st.price

    def move_since_open(self, asset: str) -> float | None:
        st = self._state.get(asset)
        if not st or st.window_open_price is None or st.window_open_price == 0:
            return None
        return (st.price - st.window_open_price) / st.window_open_price
