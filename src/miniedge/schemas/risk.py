"""Risk and inventory messages consumed by pricing and the blotter."""

from datetime import datetime

from pydantic import Field

from miniedge.common.time import utc_now
from miniedge.schemas.base import EventEnvelope


class InventoryState(EventEnvelope):
    """Per-ETF inventory state feeding quote skew."""

    etf: str
    net_qty: int = 0
    limit: int = Field(gt=0)
    utilisation: float = 0.0
    inventory_skew: float = 0.0
    ts: datetime = Field(default_factory=utc_now)

    @property
    def net_quantity(self) -> int:
        """Backward-compatible alias for net ETF inventory."""
        return self.net_qty

    @property
    def inventory_limit(self) -> int:
        """Backward-compatible alias for the ETF inventory limit."""
        return self.limit

    @property
    def limit_utilisation(self) -> float:
        """Backward-compatible alias for limit usage."""
        return self.utilisation

    @property
    def event_time(self) -> datetime:
        """Backward-compatible event timestamp alias."""
        return self.ts


class Position(EventEnvelope):
    """Per-ETF open position and mark-to-market state."""

    etf: str
    net_qty: int
    vwap_cost: float = Field(ge=0)
    mark_price: float = Field(gt=0)
    realised_pnl: float
    unrealised_pnl: float
    ts: datetime = Field(default_factory=utc_now)

    @property
    def net_quantity(self) -> int:
        """Backward-compatible alias for net ETF quantity."""
        return self.net_qty

    @property
    def event_time(self) -> datetime:
        """Backward-compatible event timestamp alias."""
        return self.ts


PositionSnapshot = Position


class PnLBreakdown(EventEnvelope):
    """Per-ETF P&L attribution used by the risk dashboard."""

    etf: str
    realised_pnl: float
    unrealised_pnl: float
    spread_pnl: float
    adverse_selection_pnl: float
    inventory_pnl: float
    residual_pnl: float = 0.0
    ts: datetime = Field(default_factory=utc_now)


class DeskRiskSnapshot(EventEnvelope):
    """Desk-level aggregate exposure and simple basket-factor risk."""

    total_realised_pnl: float
    total_unrealised_pnl: float
    gross_exposure: float = Field(ge=0)
    net_exposure: float
    worst_etf: str | None = None
    basket_risk: float
    ts: datetime = Field(default_factory=utc_now)
