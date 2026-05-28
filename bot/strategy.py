from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from bot.clob import Quote
from bot.config import Settings
from bot.fees import pair_edge_fraction, single_leg_edge_fraction
from bot.markets import Outcome, UpDownMarket

SignalType = Literal["pair_arb", "cheap_side", "late_bond"]


@dataclass
class Signal:
    kind: SignalType
    market: UpDownMarket
    outcome: Outcome | None  # None = buy both legs
    price: float
    edge: float
    size_usdc: float
    reason: str
    pair_cost: float | None = None


def _size_for_edge(settings: Settings, edge: float) -> float:
    if edge <= 0:
        return 0.0
    mult = min(12.0, edge / settings.min_pair_edge)
    size = min(settings.max_size_usdc, max(settings.base_size_usdc, settings.base_size_usdc * mult))
    return max(size, settings.min_order_usdc)


class HybridStrategy:
    """Mirrors the whale bot's three core mechanics (paper approximation)."""

    def __init__(self, settings: Settings):
        self.s = settings

    def _pair_net_edge(self, quote: Quote, market: UpDownMarket, size: float) -> float:
        if self.s.use_polymarket_fees and market.fee_schedule.fees_enabled:
            return pair_edge_fraction(
                size, quote.up_buy, quote.down_buy, market.fee_schedule.rate
            )
        return quote.pair_edge - self.s.fee_rate

    def _leg_net_edge(self, price: float, market: UpDownMarket) -> float:
        if self.s.use_polymarket_fees and market.fee_schedule.fees_enabled:
            return single_leg_edge_fraction(price, market.fee_schedule.rate)
        return 1.0 - price - self.s.fee_rate

    def evaluate(
        self,
        market: UpDownMarket,
        quote: Quote,
        spot_move: float | None,
    ) -> list[Signal]:
        signals: list[Signal] = []
        size_probe = max(self.s.base_size_usdc, self.s.min_order_usdc)
        net_edge = self._pair_net_edge(quote, market, size_probe)

        if "pair_arb" in self.s.strategies and net_edge >= self.s.min_pair_edge:
            size = _size_for_edge(self.s, net_edge)
            fee_note = "poly_fees" if self.s.use_polymarket_fees else f"flat_fee={self.s.fee_rate}"
            signals.append(
                Signal(
                    kind="pair_arb",
                    market=market,
                    outcome=None,
                    price=quote.pair_cost,
                    edge=net_edge,
                    size_usdc=size,
                    reason=f"pair_cost={quote.pair_cost:.4f} edge={net_edge:.4f} {fee_note}",
                    pair_cost=quote.pair_cost,
                )
            )

        if "cheap_side" in self.s.strategies and spot_move is not None and abs(spot_move) >= self.s.spot_move_threshold:
            if spot_move > 0:
                cheap_outcome: Outcome = "Up"
                cheap_price = quote.up_buy
            else:
                cheap_outcome = "Down"
                cheap_price = quote.down_buy
            if self.s.min_cheap_price <= cheap_price <= self.s.max_cheap_price:
                implied_edge = self._leg_net_edge(cheap_price, market)
                if implied_edge >= self.s.min_pair_edge:
                    signals.append(
                        Signal(
                            kind="cheap_side",
                            market=market,
                            outcome=cheap_outcome,
                            price=cheap_price,
                            edge=implied_edge,
                            size_usdc=_size_for_edge(self.s, implied_edge),
                            reason=f"spot_move={spot_move:+.4%} buy {cheap_outcome}@{cheap_price:.3f}",
                        )
                    )

        if "late_bond" in self.s.strategies and market.progress >= self.s.late_window_pct:
            if spot_move is not None:
                fav: Outcome = "Up" if spot_move >= 0 else "Down"
                fav_price = quote.up_buy if fav == "Up" else quote.down_buy
                if 0.80 <= fav_price <= 0.97:
                    edge = self._leg_net_edge(fav_price, market)
                    if edge > self.s.min_pair_edge:
                        signals.append(
                            Signal(
                                kind="late_bond",
                                market=market,
                                outcome=fav,
                                price=fav_price,
                                edge=edge,
                                size_usdc=_size_for_edge(self.s, edge),
                                reason=f"late_window progress={market.progress:.0%} bond {fav}@{fav_price:.3f}",
                            )
                        )

        return signals
