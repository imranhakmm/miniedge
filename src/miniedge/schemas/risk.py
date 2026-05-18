"""Risk and inventory messages consumed by pricing and the blotter."""

from datetime import datetime

from pydantic import Field

from miniedge.common.time import utc_now
from miniedge.schemas.base import EventEnvelope


class InventoryState(EventEnvelope):
    """Per-ETF inventory state feeding quote skew."""

    etf: str
    net_quantity: int
    inventory_limit: int = Field(gt=0)
    limit_utilisation: float
    inventory_skew: float
    event_time: datetime = Field(default_factory=utc_now)


class PositionSnapshot(EventEnvelope):
    """Per-ETF position, cost, and P&L shown on the Edge Board."""

    etf: str
    net_quantity: int
    vwap_cost: float = Field(ge=0)
    mark_price: float = Field(gt=0)
    realised_pnl: float
    unrealised_pnl: float
    event_time: datetime = Field(default_factory=utc_now)
