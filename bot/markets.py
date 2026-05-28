from __future__ import annotations

import ast
import time
from dataclasses import dataclass
from typing import Literal

from bot.fees import FeeSchedule
from bot.http import HttpClient

Outcome = Literal["Up", "Down"]
Interval = Literal["5m", "15m"]
Asset = Literal["btc", "eth", "sol"]

INTERVAL_SECONDS = {"5m": 300, "15m": 900, "1h": 3600}


@dataclass(frozen=True)
class UpDownMarket:
    slug: str
    title: str
    asset: str
    interval: str
    window_start: int
    window_end: int
    condition_id: str
    up_token: str
    down_token: str
    accepting_orders: bool
    closed: bool
    min_order_size: float = 5.0
    fee_schedule: FeeSchedule = FeeSchedule()

    @property
    def seconds_left(self) -> float:
        return max(0.0, self.window_end - time.time())

    @property
    def progress(self) -> float:
        span = self.window_end - self.window_start
        if span <= 0:
            return 1.0
        return min(1.0, max(0.0, 1.0 - self.seconds_left / span))


class MarketDiscovery:
    def __init__(self, http: HttpClient, gamma_host: str):
        self.http = http
        self.gamma_host = gamma_host.rstrip("/")

    def slug_for(self, asset: str, interval: str, ts: int | None = None) -> str:
        secs = INTERVAL_SECONDS[interval]
        window = (int(time.time()) // secs) * secs if ts is None else ts
        return f"{asset}-updown-{interval}-{window}"

    def fetch(self, asset: str, interval: str, ts: int | None = None) -> UpDownMarket | None:
        slug = self.slug_for(asset, interval, ts)
        url = f"{self.gamma_host}/events?slug={slug}"
        data = self.http.get_json(url)
        if not data:
            return None
        event = data[0]
        market = event["markets"][0]
        tokens = ast.literal_eval(market["clobTokenIds"])
        outcomes = ast.literal_eval(market["outcomes"])
        up_idx = outcomes.index("Up")
        down_idx = outcomes.index("Down")
        secs = INTERVAL_SECONDS[interval]
        window_start = int(slug.rsplit("-", 1)[-1])
        sched = market.get("feeSchedule") or {}
        fee = FeeSchedule(
            rate=float(sched.get("rate", 0.07)),
            exponent=int(sched.get("exponent", 1)),
            taker_only=bool(sched.get("takerOnly", True)),
            fees_enabled=bool(market.get("feesEnabled", True)),
        )
        min_sz = float(market.get("orderMinSize") or market.get("minimum_order_size") or 5)
        return UpDownMarket(
            slug=slug,
            title=event.get("title", slug),
            asset=asset,
            interval=interval,
            window_start=window_start,
            window_end=window_start + secs,
            condition_id=market["conditionId"],
            up_token=str(tokens[up_idx]),
            down_token=str(tokens[down_idx]),
            accepting_orders=bool(market.get("acceptingOrders")),
            closed=bool(event.get("closed") or market.get("closed")),
            min_order_size=min_sz,
            fee_schedule=fee,
        )

    def scan_active(self, assets: list[str], intervals: list[str]) -> list[UpDownMarket]:
        found: list[UpDownMarket] = []
        now = int(time.time())
        for asset in assets:
            for interval in intervals:
                secs = INTERVAL_SECONDS[interval]
                base = (now // secs) * secs
                for offset in (0, secs, -secs):
                    m = self.fetch(asset, interval, base + offset)
                    if m and m.accepting_orders and not m.closed:
                        found.append(m)
        # dedupe by slug
        by_slug = {m.slug: m for m in found}
        return list(by_slug.values())
