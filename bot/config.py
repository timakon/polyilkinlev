from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"


@dataclass
class Settings:
    mode: str = "paper"
    assets: list[str] = field(default_factory=lambda: ["btc", "eth"])
    intervals: list[str] = field(default_factory=lambda: ["5m", "15m"])
    poll_seconds: float = 5.0
    starting_usdc: float = 1000.0

    min_pair_edge: float = 0.008
    min_cheap_price: float = 0.05
    max_cheap_price: float = 0.35
    fee_rate: float = 0.01  # legacy flat rate if use_polymarket_fees=false
    use_polymarket_fees: bool = False
    realism_mode: bool = False
    resolution_source: str = "binance"  # binance | polymarket
    strategies: list[str] = field(default_factory=lambda: ["pair_arb", "cheap_side", "late_bond"])
    min_order_usdc: float = 5.0
    base_size_usdc: float = 12.0
    max_size_usdc: float = 150.0
    max_open_positions: int = 8

    spot_move_threshold: float = 0.0008
    late_window_pct: float = 0.75

    # Симуляция скорости исполнения (секунды ожидания + повторный запрос цены)
    execution_latency_sec: float = 0.0
    slippage_bps: float = 10.0
    skip_if_edge_gone: bool = True

    gamma_host: str = "https://gamma-api.polymarket.com"
    clob_host: str = "https://clob.polymarket.com"
    user_agent: str = "polymarket-paper-bot/0.1"

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv(ROOT / ".env")
        assets = [a.strip().lower() for a in os.getenv("BOT_ASSETS", "btc,eth").split(",") if a.strip()]
        intervals = [i.strip().lower() for i in os.getenv("BOT_INTERVALS", "5m,15m").split(",") if i.strip()]
        realism = os.getenv("BOT_REALISM", "").lower() in ("1", "true", "yes")
        resolution = os.getenv("BOT_RESOLUTION", "polymarket" if realism else "binance").lower()
        strategies_raw = os.getenv(
            "BOT_STRATEGIES",
            "pair_arb" if realism else "pair_arb,cheap_side,late_bond",
        )
        return cls(
            mode=os.getenv("BOT_MODE", "paper").lower(),
            assets=assets,
            intervals=intervals,
            poll_seconds=float(os.getenv("BOT_POLL_SECONDS", "5")),
            starting_usdc=float(os.getenv("BOT_STARTING_USDC", "1000")),
            min_pair_edge=float(os.getenv("BOT_MIN_PAIR_EDGE", "0.008")),
            min_cheap_price=float(os.getenv("BOT_MIN_CHEAP_PRICE", "0.05")),
            max_cheap_price=float(os.getenv("BOT_MAX_CHEAP_PRICE", "0.35")),
            fee_rate=float(os.getenv("BOT_FEE_RATE", "0.01")),
            use_polymarket_fees=os.getenv("BOT_USE_POLY_FEES", "").lower() in ("1", "true", "yes")
            or realism,
            realism_mode=realism,
            resolution_source=resolution,
            strategies=[s.strip() for s in strategies_raw.split(",") if s.strip()],
            min_order_usdc=float(os.getenv("BOT_MIN_ORDER_USDC", "5")),
            base_size_usdc=float(os.getenv("BOT_BASE_SIZE_USDC", "12")),
            max_size_usdc=float(os.getenv("BOT_MAX_SIZE_USDC", "30" if realism else "150")),
            max_open_positions=int(os.getenv("BOT_MAX_OPEN_POSITIONS", "8")),
            execution_latency_sec=float(os.getenv("BOT_EXECUTION_LATENCY_SEC", "0")),
            slippage_bps=float(os.getenv("BOT_SLIPPAGE_BPS", "10")),
            skip_if_edge_gone=os.getenv("BOT_SKIP_IF_EDGE_GONE", "true").lower()
            in ("1", "true", "yes"),
        )
