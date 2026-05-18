"""Position keeping and VWAP realised-P&L mechanics."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from miniedge.common.time import utc_now
from miniedge.schemas import Position, Side, Trade


@dataclass
class PositionState:
    """Mutable per-ETF position state."""

    etf: str
    net_qty: int = 0
    vwap_cost: float = 0.0
    realised_pnl: float = 0.0
    mark_price: float = 1.0
    ts: datetime | None = None

    @property
    def unrealised_pnl(self) -> float:
        """Mark-to-market on the current open position."""
        return self.net_qty * (self.mark_price - self.vwap_cost)

    def snapshot(self, *, correlation_id: str) -> Position:
        """Return an immutable position message for bus publication."""
        return Position(
            etf=self.etf,
            net_qty=self.net_qty,
            vwap_cost=self.vwap_cost,
            realised_pnl=self.realised_pnl,
            unrealised_pnl=self.unrealised_pnl,
            mark_price=self.mark_price,
            ts=self.ts or utc_now(),
            correlation_id=correlation_id,
        )


class PositionKeeper:
    """Maintains ETF net quantity, VWAP cost, realised and unrealised P&L."""

    def __init__(self) -> None:
        self._positions: dict[str, PositionState] = {}

    def get(self, etf: str) -> PositionState:
        """Return mutable state for an ETF, creating it if needed."""
        return self._positions.setdefault(etf, PositionState(etf=etf))

    def all(self) -> tuple[PositionState, ...]:
        """Return all positions in deterministic ETF order."""
        return tuple(self._positions[etf] for etf in sorted(self._positions))

    def mark(self, etf: str, mark_price: float, ts: datetime) -> PositionState:
        """Update the mark price used for unrealised P&L."""
        state = self.get(etf)
        state.mark_price = mark_price
        state.ts = ts
        return state

    def apply_trade(self, trade: Trade) -> PositionState:
        """Apply a desk-side trade to VWAP and realised P&L."""
        state = self.get(trade.etf)
        signed_qty = trade.quantity if trade.side is Side.BUY else -trade.quantity
        if state.net_qty == 0:
            state.net_qty = signed_qty
            state.vwap_cost = trade.price
            state.mark_price = trade.fair_value_at_trade
            state.ts = trade.ts
            return state

        if _same_direction(state.net_qty, signed_qty):
            old_abs = abs(state.net_qty)
            new_abs = old_abs + abs(signed_qty)
            state.vwap_cost = (
                state.vwap_cost * old_abs + trade.price * abs(signed_qty)
            ) / new_abs
            state.net_qty += signed_qty
            state.mark_price = trade.fair_value_at_trade
            state.ts = trade.ts
            return state

        closed_qty = min(abs(state.net_qty), abs(signed_qty))
        existing_sign = 1 if state.net_qty > 0 else -1
        state.realised_pnl += closed_qty * (trade.price - state.vwap_cost) * existing_sign
        residual_qty = state.net_qty + signed_qty
        state.net_qty = residual_qty
        if residual_qty == 0:
            state.vwap_cost = 0.0
        elif _same_direction(residual_qty, signed_qty):
            state.vwap_cost = trade.price
        state.mark_price = trade.fair_value_at_trade
        state.ts = trade.ts
        return state


def _same_direction(left: int, right: int) -> bool:
    return (left >= 0 and right >= 0) or (left <= 0 and right <= 0)
