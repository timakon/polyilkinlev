from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from bot.clob import ClobClient, Quote
from bot.config import Settings
from bot.fees import pair_edge_fraction
from bot.markets import UpDownMarket
from bot.paper import OpenPosition, PaperBroker
from bot.store import Store
from bot.strategy import Signal

logger = logging.getLogger(__name__)


@dataclass
class FillResult:
    position: OpenPosition | None
    latency_sec: float
    pair_cost_signal: float | None
    pair_cost_fill: float | None
    edge_signal: float
    edge_fill: float | None
    skipped: bool
    skip_reason: str = ""


def apply_buy_slippage(quote: Quote, slippage_bps: float) -> Quote:
    """Покупка дороже: цена buy увеличивается."""
    if slippage_bps <= 0:
        return quote
    m = 1.0 + slippage_bps / 10_000.0
    return Quote(
        up_buy=min(0.999, quote.up_buy * m),
        down_buy=min(0.999, quote.down_buy * m),
        up_sell=quote.up_sell,
        down_sell=quote.down_sell,
    )


class LatencyExecutor:
    def __init__(
        self,
        settings: Settings,
        clob: ClobClient,
        broker: PaperBroker,
        store: Store,
    ):
        self.settings = settings
        self.clob = clob
        self.broker = broker
        self.store = store

    def try_fill(self, sig: Signal, quote_signal: Quote) -> FillResult:
        market = sig.market
        lat = self.settings.execution_latency_sec
        edge_signal = sig.edge
        pair_signal = quote_signal.pair_cost if sig.kind == "pair_arb" else None

        if lat > 0:
            time.sleep(lat)

        try:
            quote_fill = self.clob.quote(market)
        except Exception as err:
            result = FillResult(
                position=None,
                latency_sec=lat,
                pair_cost_signal=pair_signal,
                pair_cost_fill=None,
                edge_signal=edge_signal,
                edge_fill=None,
                skipped=True,
                skip_reason=f"quote_after_latency: {err}",
            )
            self._log_attempt(sig, quote_signal, result)
            return result

        quote_fill = apply_buy_slippage(quote_fill, self.settings.slippage_bps)
        pair_fill = quote_fill.pair_cost
        if sig.kind == "pair_arb":
            if self.settings.use_polymarket_fees and market.fee_schedule.fees_enabled:
                edge_fill_net = pair_edge_fraction(
                    sig.size_usdc,
                    quote_fill.up_buy,
                    quote_fill.down_buy,
                    market.fee_schedule.rate,
                )
            else:
                edge_fill_net = quote_fill.pair_edge - self.settings.fee_rate
        else:
            edge_fill_net = sig.edge

        if sig.kind == "pair_arb" and self.settings.skip_if_edge_gone:
            if edge_fill_net < self.settings.min_pair_edge:
                result = FillResult(
                    position=None,
                    latency_sec=lat,
                    pair_cost_signal=pair_signal,
                    pair_cost_fill=pair_fill,
                    edge_signal=edge_signal,
                    edge_fill=edge_fill_net,
                    skipped=True,
                    skip_reason=f"edge_gone: было {edge_signal:.4f} стало {edge_fill_net:.4f}",
                )
                self._log_attempt(sig, quote_signal, result)
                logger.info(
                    "SKIP %s latency=%.2fs | pair %.4f→%.4f edge %.4f→%.4f | %s",
                    market.slug,
                    lat,
                    pair_signal or 0,
                    pair_fill,
                    edge_signal,
                    edge_fill_net,
                    result.skip_reason,
                )
                return result

        pos = self.broker.execute(sig, quote_fill)
        if not pos:
            result = FillResult(
                position=None,
                latency_sec=lat,
                pair_cost_signal=pair_signal,
                pair_cost_fill=pair_fill,
                edge_signal=edge_signal,
                edge_fill=edge_fill_net,
                skipped=True,
                skip_reason="execute_failed: cash/duplicate",
            )
            self._log_attempt(sig, quote_signal, result)
            return result

        result = FillResult(
            position=pos,
            latency_sec=lat,
            pair_cost_signal=pair_signal,
            pair_cost_fill=pair_fill,
            edge_signal=edge_signal,
            edge_fill=edge_fill_net,
            skipped=False,
        )
        self._log_attempt(sig, quote_signal, result)
        delta_pair = ""
        if pair_signal is not None and pair_fill is not None:
            delta_pair = f" pair {pair_signal:.4f}→{pair_fill:.4f}"
        logger.info(
            "FILL %s %s latency=%.2fs edge %.4f→%.4f%s | cash=$%.2f",
            sig.kind,
            market.slug,
            lat,
            edge_signal,
            edge_fill_net if edge_fill_net is not None else 0,
            delta_pair,
            self.broker.portfolio.cash,
        )
        return result

    def _log_attempt(self, sig: Signal, quote_signal: Quote, result: FillResult) -> None:
        self.store.log_fill_attempt(
            {
                "kind": sig.kind,
                "slug": sig.market.slug,
                "latency_sec": result.latency_sec,
                "pair_cost_signal": result.pair_cost_signal,
                "pair_cost_fill": result.pair_cost_fill,
                "edge_signal": result.edge_signal,
                "edge_fill": result.edge_fill,
                "filled": 0 if result.skipped else 1,
                "skip_reason": result.skip_reason,
                "up_buy_signal": quote_signal.up_buy,
                "down_buy_signal": quote_signal.down_buy,
            }
        )
