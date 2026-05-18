"""Execution messages emitted by AMM and RFQ workflows."""

from datetime import datetime

from pydantic import Field

from miniedge.common.time import utc_now
from miniedge.schemas.base import EventEnvelope
from miniedge.schemas.enums import Side, TradeChannel


class Trade(EventEnvelope):
    """ETF execution entering booking and risk."""

    trade_id: str
    etf: str
    side: Side
    quantity: int = Field(gt=0)
    price: float = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    channel: TradeChannel
    client_id: str | None = None
    rfq_id: str | None = None
    quote_id: str | None = None
    fair_value_at_fill: float = Field(gt=0)
    executed_at: datetime = Field(default_factory=utc_now)

    @property
    def notional(self) -> float:
        """Trade notional in listing currency."""
        return self.quantity * self.price
