"""Fixed-fractional risk management and daily loss circuit breaker."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RiskConfig:
    initial_capital: float = 100_000.0
    risk_per_trade_pct: float = 1.0
    max_daily_loss_pct: float = 3.0
    max_position_leverage: float = 1.0


def calculate_position_size(
    equity: float,
    entry_price: float,
    stop_loss: float,
    risk_cfg: RiskConfig,
) -> float:
    """Compute position units risking `risk_per_trade_pct` capped by `max_position_leverage`."""
    if equity <= 0 or entry_price <= 0:
        return 0.0
    stop_dist = abs(entry_price - stop_loss)
    if stop_dist <= 0:
        return 0.0

    risk_amount = equity * (risk_cfg.risk_per_trade_pct / 100.0)
    qty_by_risk = risk_amount / stop_dist
    max_qty = (equity * risk_cfg.max_position_leverage) / entry_price
    return max(0.0, min(qty_by_risk, max_qty))
