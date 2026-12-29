"""Safe JSON-backed Paper Broker for dry-running signals and TradingView webhooks."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from src.brokers.base import BrokerAdapter, OrderRequest, OrderResult

DEFAULT_STATE_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "paper_state.json"


class PaperBroker(BrokerAdapter):
    def __init__(
        self,
        initial_equity: float = 100_000.0,
        state_path: Path = DEFAULT_STATE_PATH,
    ) -> None:
        self.state_path = Path(state_path)
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        if self.state_path.exists():
            self.state: Dict[str, Any] = json.loads(self.state_path.read_text(encoding="utf-8"))
        else:
            self.state = {
                "equity": float(initial_equity),
                "positions": [],
                "orders": [],
            }
            self._save()

    def _save(self) -> None:
        self.state_path.write_text(json.dumps(self.state, indent=2), encoding="utf-8")

    def get_account_equity(self) -> float:
        return float(self.state["equity"])

    def get_positions(self) -> List[Dict[str, Any]]:
        return list(self.state["positions"])

    def place_order(self, order: OrderRequest) -> OrderResult:
        if order.quantity <= 0:
            return OrderResult(
                order_id="",
                status="REJECTED",
                symbol=order.symbol,
                side=order.side,
                quantity=order.quantity,
                message="Quantity must be positive",
            )

        oid = f"PAPER-{uuid.uuid4().hex[:10].upper()}"
        ts = datetime.now(timezone.utc).isoformat()
        rec = {
            "order_id": oid,
            "timestamp": ts,
            "symbol": order.symbol,
            "side": order.side,
            "quantity": round(order.quantity, 6),
            "order_type": order.order_type,
            "fill_price": order.price,
            "stop_loss": order.stop_loss,
            "take_profit": order.take_profit,
            "lot_size": float(order.lot_size or 1.0),
            "trade_type": order.trade_type,
            "holding_time": order.holding_time,
            "reason": order.reason,
            "tag": order.tag,
        }
        self.state["orders"].append(rec)
        self.state["positions"].append(rec)
        self._save()
        return OrderResult(
            order_id=oid,
            status="FILLED",
            symbol=order.symbol,
            side=order.side,
            quantity=order.quantity,
            fill_price=order.price,
            message="Paper order logged (no real money risked)",
        )

    def close_position(self, order_id: str, exit_price: float, reason: str = "MANUAL") -> Dict[str, Any]:
        """Close an open paper position and update account equity + closed journal."""
        pos = None
        remaining = []
        for p in self.state["positions"]:
            if p["order_id"] == order_id and pos is None:
                pos = p
            else:
                remaining.append(p)
        if pos is None:
            raise ValueError(f"Open paper position {order_id!r} not found")

        entry = float(pos["fill_price"] or exit_price)
        qty = float(pos["quantity"])
        if pos["side"] == "BUY":
            pnl = (exit_price - entry) * qty
        else:
            pnl = (entry - exit_price) * qty

        self.state["equity"] = round(float(self.state["equity"]) + pnl, 2)
        self.state["positions"] = remaining
        closed = {
            **pos,
            "exit_timestamp": datetime.now(timezone.utc).isoformat(),
            "exit_price": round(float(exit_price), 4),
            "pnl": round(pnl, 2),
            "exit_reason": reason,
        }
        self.state.setdefault("closed", []).append(closed)
        self._save()
        return closed

    def get_closed_trades(self) -> List[Dict[str, Any]]:
        return list(self.state.get("closed", []))

    def reset(self, initial_equity: float = 100_000.0) -> None:
        self.state = {
            "equity": float(initial_equity),
            "positions": [],
            "orders": [],
            "closed": [],
        }
        self._save()
