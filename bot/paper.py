from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from bot.clob import Quote
from bot.config import Settings
from bot.fees import FeeSchedule, taker_fee_on_notional, taker_fee_usdc
from bot.markets import Outcome, UpDownMarket
from bot.resolution import MarketResolution
from bot.spot import SpotFeed
from bot.strategy import Signal

logger = logging.getLogger(__name__)


@dataclass
class Leg:
    outcome: Outcome
    price: float
    shares: float
    cost: float
    fee: float


@dataclass
class OpenPosition:
    market: UpDownMarket
    legs: list[Leg]
    kind: str
    opened_at: float = field(default_factory=time.time)


@dataclass
class Portfolio:
    cash: float
    positions: dict[str, OpenPosition] = field(default_factory=dict)

    @property
    def open_count(self) -> int:
        return len(self.positions)

    def locked_cost(self) -> float:
        return sum(sum(l.cost + l.fee for l in p.legs) for p in self.positions.values())

    def equity(self) -> float:
        return self.cash + self.locked_cost()


class PaperBroker:
    def __init__(
        self,
        settings: Settings,
        spot: SpotFeed,
        resolver: MarketResolution | None = None,
    ):
        self.settings = settings
        self.spot = spot
        self.resolver = resolver
        self.portfolio = Portfolio(cash=settings.starting_usdc)

    def _fee_for_leg(self, shares: float, price: float, market: UpDownMarket) -> float:
        if self.settings.use_polymarket_fees:
            if not market.fee_schedule.fees_enabled:
                return 0.0
            return taker_fee_usdc(shares, price, market.fee_schedule.rate)
        return shares * price * self.settings.fee_rate

    def _buy_leg(
        self,
        market: UpDownMarket,
        outcome: Outcome,
        price: float,
        notional: float,
    ) -> Leg | None:
        if price <= 0 or price >= 1:
            return None
        min_sz = max(self.settings.min_order_usdc, market.min_order_size)
        if notional < min_sz:
            return None
        shares = notional / price
        fee = self._fee_for_leg(shares, price, market)
        total = notional + fee
        if self.portfolio.cash < total:
            return None
        self.portfolio.cash -= total
        return Leg(outcome=outcome, price=price, shares=shares, cost=notional, fee=fee)

    def execute(self, signal: Signal, quote: Quote) -> OpenPosition | None:
        m = signal.market
        if m.slug in self.portfolio.positions:
            return None

        legs: list[Leg] = []
        if signal.kind == "pair_arb":
            half = signal.size_usdc / 2.0
            up = self._buy_leg(m, "Up", quote.up_buy, half)
            down = self._buy_leg(m, "Down", quote.down_buy, half)
            if not up or not down:
                for leg in (up, down):
                    if leg:
                        self.portfolio.cash += leg.cost + leg.fee
                return None
            legs = [up, down]
        else:
            if signal.outcome is None:
                return None
            price = quote.up_buy if signal.outcome == "Up" else quote.down_buy
            leg = self._buy_leg(m, signal.outcome, price, signal.size_usdc)
            if not leg:
                return None
            legs = [leg]

        pos = OpenPosition(market=m, legs=legs, kind=signal.kind)
        self.portfolio.positions[m.slug] = pos
        return pos

    def _winner_binance(self, market: UpDownMarket) -> Outcome:
        move = self.spot.move_since_open(market.asset)
        if move is None or move >= 0:
            return "Up"
        return "Down"

    def _winner_polymarket(self, market: UpDownMarket) -> Outcome | None:
        if not self.resolver:
            return None
        return self.resolver.fetch_polymarket_winner(market)

    def resolve_market(self, market: UpDownMarket) -> float | None:
        pos = self.portfolio.positions.pop(market.slug, None)
        if not pos:
            return None

        winning: Outcome | None = None
        source = self.settings.resolution_source
        if source == "polymarket":
            winning = self._winner_polymarket(market)
            if winning is None and self.settings.realism_mode:
                logger.warning(
                    "polymarket resolution unavailable for %s — PnL not settled",
                    market.slug,
                )
                self.portfolio.positions[market.slug] = pos
                return None
        if winning is None:
            winning = self._winner_binance(market)
            if source == "polymarket":
                logger.debug("resolution fallback binance for %s → %s", market.slug, winning)

        payout = 0.0
        for leg in pos.legs:
            if leg.outcome == winning:
                payout += leg.shares * 1.0
        self.portfolio.cash += payout
        pnl = payout - sum(l.cost + l.fee for l in pos.legs)
        return pnl
