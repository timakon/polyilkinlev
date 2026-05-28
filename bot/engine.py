from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable

from bot.clob import ClobClient
from bot.config import Settings
from bot.http import HttpClient
from bot.markets import MarketDiscovery, UpDownMarket
from bot.execution import LatencyExecutor
from bot.paper import PaperBroker
from bot.resolution import MarketResolution
from bot.spot import SpotFeed
from bot.store import Store
from bot.strategy import HybridStrategy, Signal

logger = logging.getLogger(__name__)


class BotEngine:
    def __init__(self, settings: Settings, store: Store):
        self.settings = settings
        self.store = store
        http = HttpClient(settings.user_agent)
        self.discovery = MarketDiscovery(http, settings.gamma_host)
        self.clob = ClobClient(http, settings.clob_host)
        self.spot = SpotFeed(http)
        self.strategy = HybridStrategy(settings)
        self.resolver = MarketResolution(http, settings.gamma_host)
        self.broker = PaperBroker(settings, self.spot, self.resolver)
        self.executor = LatencyExecutor(settings, self.clob, self.broker, store)
        self._tracked: dict[str, UpDownMarket] = {}
        self._running = False
        self._label = ""

    def _bind_spot_windows(self, markets: list[UpDownMarket]) -> None:
        for m in markets:
            self.spot.bind_window(m.asset, m.window_start)
            self.spot.fetch(m.asset)

    def _maybe_resolve_expired(self) -> None:
        now = time.time()
        for slug, market in list(self._tracked.items()):
            if now < market.window_end + 3:
                continue
            pnl = self.broker.resolve_market(market)
            if pnl is not None:
                self.store.log_resolution(slug, "Up/Down(by spot)", pnl, {"slug": slug})
                logger.info("resolved %s pnl=$%.2f", slug, pnl)
            self._tracked.pop(slug, None)

    def tick(self) -> dict:
        self._maybe_resolve_expired()
        markets = self.discovery.scan_active(self.settings.assets, self.settings.intervals)
        self._bind_spot_windows(markets)
        stats = {"markets": len(markets), "signals": 0, "trades": 0, "fills": 0, "skipped_latency": 0}

        for market in markets:
            self._tracked[market.slug] = market

        def _quote_market(market: UpDownMarket):
            try:
                return market, self.clob.quote(market), None
            except Exception as err:
                return market, None, err

        with ThreadPoolExecutor(max_workers=6) as pool:
            quoted = list(pool.map(_quote_market, markets))

        best_pair_edge: float | None = None
        best_pair_slug: str | None = None
        for market, quote, err in quoted:
            if err is not None:
                logger.warning("quote failed %s: %s", market.slug, err)
                continue
            if quote.up_buy <= 0 or quote.down_buy <= 0:
                continue
            net_edge = self.strategy._pair_net_edge(
                quote, market, self.settings.base_size_usdc
            )
            if best_pair_edge is None or net_edge > best_pair_edge:
                best_pair_edge = net_edge
                best_pair_slug = market.slug
            if self.broker.portfolio.open_count >= self.settings.max_open_positions:
                break

            move = self.spot.move_since_open(market.asset)
            signals = self.strategy.evaluate(market, quote, move)
            stats["signals"] += len(signals)

            for sig in signals:
                self.store.log_signal(
                    {
                        "kind": sig.kind,
                        "slug": market.slug,
                        "outcome": sig.outcome,
                        "price": sig.price,
                        "edge": sig.edge,
                        "size_usdc": sig.size_usdc,
                        "reason": sig.reason,
                    }
                )
                logger.info(
                    "SIGNAL %s %s outcome=%s edge=%.4f price=%.4f size=$%.2f | %s",
                    sig.kind,
                    market.slug,
                    sig.outcome or "-",
                    sig.edge,
                    sig.price,
                    sig.size_usdc,
                    sig.reason,
                )
                fill = self.executor.try_fill(sig, quote)
                if fill.skipped:
                    stats["skipped_latency"] += 1
                    continue
                if not fill.position:
                    continue
                stats["fills"] += 1
                stats["trades"] += 1
                pos = fill.position
                for leg in pos.legs:
                    self.store.log_trade(
                        {
                            "slug": market.slug,
                            "outcome": leg.outcome,
                            "side": "BUY",
                            "price": leg.price,
                            "size_usdc": leg.cost,
                            "shares": leg.shares,
                            "fee": leg.fee,
                            "kind": sig.kind,
                        }
                    )

        stats["best_pair_edge"] = best_pair_edge
        stats["best_pair_slug"] = best_pair_slug
        self.store.log_snapshot(
            self.broker.portfolio.cash,
            self.broker.portfolio.equity(),
            self.broker.portfolio.open_count,
            stats,
        )
        return stats

    def run_forever(self, should_stop: Callable[[], bool] | None = None) -> None:
        self._running = True
        logger.info(
            "starting paper bot assets=%s intervals=%s poll=%ss",
            self.settings.assets,
            self.settings.intervals,
            self.settings.poll_seconds,
        )
        while self._running:
            if should_stop and should_stop():
                break
            try:
                stats = self.tick()
                logger.debug("tick %s", stats)
            except Exception:
                logger.exception("tick error")
            time.sleep(self.settings.poll_seconds)

    def run_for_minutes(
        self,
        minutes: float,
        should_stop: Callable[[], bool] | None = None,
    ) -> dict:
        """Run loop for a fixed duration; return aggregated session stats."""
        self._running = True
        deadline = time.time() + minutes * 60
        session = {
            "ticks": 0,
            "signals": 0,
            "trades": 0,
            "fills": 0,
            "skipped_latency": 0,
            "markets_seen": 0,
            "latency_sec": self.settings.execution_latency_sec,
        }
        logger.info(
            "session start: %.1f min, poll=%ss, latency=%.2fs, slippage=%sbps, %s",
            minutes,
            self.settings.poll_seconds,
            self.settings.execution_latency_sec,
            self.settings.slippage_bps,
            self._label or "default",
        )
        if self.settings.realism_mode or self.settings.use_polymarket_fees:
            logger.info(
                "realism: poly_fees=%s resolution=%s strategies=%s max_size=$%.0f",
                self.settings.use_polymarket_fees,
                self.settings.resolution_source,
                self.settings.strategies,
                self.settings.max_size_usdc,
            )
        while self._running and time.time() < deadline:
            if should_stop and should_stop():
                break
            try:
                stats = self.tick()
                session["ticks"] += 1
                session["signals"] += stats["signals"]
                session["trades"] += stats["trades"]
                session["fills"] += stats.get("fills", 0)
                session["skipped_latency"] += stats.get("skipped_latency", 0)
                session["markets_seen"] = max(session["markets_seen"], stats["markets"])
                left = max(0, int(deadline - time.time()))
                logger.info(
                    "tick #%d | markets=%d signals=%d trades=%d skip=%d | осталось ~%ds",
                    session["ticks"],
                    stats["markets"],
                    stats["signals"],
                    stats["trades"],
                    stats.get("skipped_latency", 0),
                    left,
                )
                if session["ticks"] == 1 or session["ticks"] % 10 == 0:
                    summ = self.store.summary()
                    best = stats.get("best_pair_edge")
                    best_slug = stats.get("best_pair_slug") or "-"
                    best_s = f"{best:+.4f}" if best is not None else "n/a"
                    logger.info(
                        "PROGRESS cash=$%.2f equity=$%.2f open=%d | "
                        "resolved_pnl=$%.2f fills=%s skip=%s edge_gone=%s | "
                        "best_pair %s edge=%s",
                        self.broker.portfolio.cash,
                        self.broker.portfolio.equity(),
                        self.broker.portfolio.open_count,
                        summ.get("resolved_pnl", 0),
                        summ.get("filled", 0),
                        summ.get("skipped", 0),
                        summ.get("skipped_edge_gone", 0),
                        best_slug,
                        best_s,
                    )
            except Exception:
                logger.exception("tick error")
            time.sleep(self.settings.poll_seconds)
        self._running = False
        # resolve anything still open at session end
        for slug in list(self._tracked.keys()):
            market = self._tracked.get(slug)
            if market:
                pnl = self.broker.resolve_market(market)
                if pnl is not None:
                    self.store.log_resolution(slug, "Up/Down(by spot)", pnl, {"slug": slug})
                    logger.info("resolved %s pnl=$%.2f", slug, pnl)
        logger.info("session end: %s", session)
        return session

    def stop(self) -> None:
        self._running = False
