from __future__ import annotations

from dataclasses import dataclass

# https://docs.polymarket.com/trading/fees — fee = C × feeRate × p × (1 - p)
CRYPTO_TAKER_FEE_RATE = 0.07
FEE_DECIMALS = 5


@dataclass(frozen=True)
class FeeSchedule:
    rate: float = CRYPTO_TAKER_FEE_RATE
    exponent: int = 1
    taker_only: bool = True
    fees_enabled: bool = True


def taker_fee_usdc(shares: float, price: float, fee_rate: float = CRYPTO_TAKER_FEE_RATE) -> float:
    """USDC taker fee for C shares at price p (crypto default feeRate=0.07)."""
    if shares <= 0 or price <= 0 or price >= 1:
        return 0.0
    raw = shares * fee_rate * price * (1.0 - price)
    return round(raw, FEE_DECIMALS)


def taker_fee_on_notional(notional_usdc: float, price: float, fee_rate: float = CRYPTO_TAKER_FEE_RATE) -> float:
    if price <= 0 or price >= 1:
        return 0.0
    shares = notional_usdc / price
    return taker_fee_usdc(shares, price, fee_rate)


def pair_arb_cost_and_edge(
    size_usdc: float,
    up_buy: float,
    down_buy: float,
    fee_rate: float = CRYPTO_TAKER_FEE_RATE,
) -> tuple[float, float, float]:
    """
    Equal-USDC pair buy (taker both legs).
    Returns (total_cost, min_payout, edge_usdc).
    """
    if up_buy <= 0 or down_buy <= 0 or up_buy >= 1 or down_buy >= 1:
        return 0.0, 0.0, -1.0
    half = size_usdc / 2.0
    sh_up = half / up_buy
    sh_dn = half / down_buy
    fee_up = taker_fee_usdc(sh_up, up_buy, fee_rate)
    fee_dn = taker_fee_usdc(sh_dn, down_buy, fee_rate)
    cost = size_usdc + fee_up + fee_dn
    min_payout = min(sh_up, sh_dn)
    return cost, min_payout, min_payout - cost


def pair_edge_fraction(
    size_usdc: float,
    up_buy: float,
    down_buy: float,
    fee_rate: float = CRYPTO_TAKER_FEE_RATE,
) -> float:
    """Edge as fraction of cost (for thresholds like min_pair_edge)."""
    cost, _, edge_usdc = pair_arb_cost_and_edge(size_usdc, up_buy, down_buy, fee_rate)
    if cost <= 0:
        return -1.0
    return edge_usdc / cost


def single_leg_edge_fraction(price: float, fee_rate: float = CRYPTO_TAKER_FEE_RATE) -> float:
    """Buy one side at price p, win $1/share: edge fraction on notional."""
    fee = taker_fee_on_notional(1.0, price, fee_rate)
    cost = price + fee
    if cost <= 0:
        return -1.0
    return (1.0 - cost) / cost
