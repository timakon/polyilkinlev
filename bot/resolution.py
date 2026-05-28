from __future__ import annotations

import ast
import logging

from bot.http import HttpClient
from bot.markets import Outcome, UpDownMarket

logger = logging.getLogger(__name__)


def winning_outcome_from_gamma_prices(outcomes: list[str], prices: list[str]) -> Outcome | None:
    """Parse Gamma outcomePrices when market is closed (e.g. ['0','1'])."""
    if len(outcomes) < 2 or len(prices) < 2:
        return None
    floats = [float(p) for p in prices]
    if max(floats) < 0.9:
        return None
    idx = floats.index(max(floats))
    name = outcomes[idx]
    if name in ("Up", "Down"):
        return name  # type: ignore[return-value]
    return None


class MarketResolution:
    def __init__(self, http: HttpClient, gamma_host: str):
        self.http = http
        self.gamma_host = gamma_host.rstrip("/")

    def fetch_polymarket_winner(self, market: UpDownMarket) -> Outcome | None:
        url = f"{self.gamma_host}/events?slug={market.slug}"
        try:
            data = self.http.get_json(url)
        except Exception as err:
            logger.warning("gamma resolution fetch %s: %s", market.slug, err)
            return None
        if not data:
            return None
        mk = data[0]["markets"][0]
        if not (mk.get("closed") or data[0].get("closed")):
            return None
        outcomes = ast.literal_eval(mk["outcomes"])
        prices = ast.literal_eval(mk["outcomePrices"])
        return winning_outcome_from_gamma_prices(outcomes, prices)
