"""Abstract broker adapter interface.

Subclass this to connect Zerodha Kite, Dhan, Upstox, Angel One, Binance, or Alpaca
without touching the Fibonacci strategy or API code.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Optional


@dataclass
class OrderRequest:
    symbol: str
    side: str          # BUY | SELL
    quantity: float
    order_type: str = "MARKET"  # MARKET | LIMIT
    price: Optional[float] = None
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    lot_size: float = 1.0
    trade_type: str = "POSITIONAL"
    holding_time: str = "2 – 8 weeks"
    reason: str = ""
    tag: str = "fib_algo"


@dataclass
class OrderResult:
    order_id: str
    status: str        # FILLED | REJECTED | PENDING
    symbol: str
    side: str
    quantity: float
    fill_price: Optional[float] = None
    message: str = ""


class BrokerAdapter(ABC):
    """Common contract for paper and live broker integrations."""

    @abstractmethod
    def place_order(self, order: OrderRequest) -> OrderResult:
        raise NotImplementedError

    @abstractmethod
    def get_positions(self) -> List[Dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    def get_account_equity(self) -> float:
        raise NotImplementedError
