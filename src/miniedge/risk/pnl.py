"""P&L attribution for spread, adverse selection, and inventory."""

from __future__ import annotations

from dataclasses import dataclass

from miniedge.common.time import utc_now
from miniedge.schemas import PnLBreakdown, Side, Trade


@dataclass
class PendingMarkout:
    """Trade waiting for a future fair-value markout."""

    trade: Trade
    remaining_marks: int


@dataclass
class PnLState:
    """Mutable P&L attribution state for one ETF."""

    etf: str
    spread_pnl: float = 0.0
    adverse_selection_pnl: float = 0.0


class PnLAttributor:
    """Tracks immediate execution edge and delayed markout attribution."""

    def __init__(self, markout_horizon_steps: int) -> None:
        self._horizon = markout_horizon_steps
        self._states: dict[str, PnLState] = {}
        self._pending: dict[str, list[PendingMarkout]] = {}

    def state(self, etf: str) -> PnLState:
        """Return P&L attribution state for an ETF."""
        return self._states.setdefault(etf, PnLState(etf=etf))

    def record_trade(self, trade: Trade) -> None:
        """Capture execution spread and queue trade for markout attribution."""
        sign = _desk_edge_sign(trade.side)
        state = self.state(trade.etf)
        state.spread_pnl += trade.quantity * (trade.price - trade.fair_value_at_trade) * sign
        self._pending.setdefault(trade.etf, []).append(
            PendingMarkout(trade=trade, remaining_marks=self._horizon)
        )

    def mark(self, etf: str, fair_value: float) -> None:
        """Advance markout attribution using a new fair-value mark."""
        pending = self._pending.get(etf, [])
        still_pending: list[PendingMarkout] = []
        for item in pending:
            item.remaining_marks -= 1
            if item.remaining_marks > 0:
                still_pending.append(item)
                continue
            sign = _desk_edge_sign(item.trade.side)
            self.state(etf).adverse_selection_pnl += (
                item.trade.quantity
                * (item.trade.fair_value_at_trade - fair_value)
                * sign
            )
        self._pending[etf] = still_pending

    def breakdown(
        self,
        *,
        etf: str,
        realised_pnl: float,
        unrealised_pnl: float,
        correlation_id: str,
    ) -> PnLBreakdown:
        """Return a reconciled P&L breakdown for one ETF."""
        state = self.state(etf)
        total = realised_pnl + unrealised_pnl
        inventory_pnl = total - state.spread_pnl - state.adverse_selection_pnl
        return PnLBreakdown(
            etf=etf,
            realised_pnl=realised_pnl,
            unrealised_pnl=unrealised_pnl,
            spread_pnl=state.spread_pnl,
            adverse_selection_pnl=state.adverse_selection_pnl,
            inventory_pnl=inventory_pnl,
            residual_pnl=0.0,
            ts=utc_now(),
            correlation_id=correlation_id,
        )


def _desk_edge_sign(side: Side) -> float:
    return 1.0 if side is Side.SELL else -1.0
