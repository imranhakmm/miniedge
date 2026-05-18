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


class PositionSnapshot(EventEnvelope):
    """Per-ETF position, cost, and P&L shown on the Edge Board."""

    etf: str
    net_quantity: int
    vwap_cost: float = Field(ge=0)
    mark_price: float = Field(gt=0)
    realised_pnl: float
    unrealised_pnl: float
    event_time: datetime = Field(default_factory=utc_now)
