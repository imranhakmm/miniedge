"""Execution and venue messages emitted by AMM and RFQ workflows."""

from datetime import datetime

from pydantic import AliasChoices, Field, model_validator

from miniedge.common.time import utc_now
from miniedge.schemas.base import EventEnvelope, VersionedModel
from miniedge.schemas.enums import OrderState, OrderType, Side, TimeInForce, TradeChannel


class Order(EventEnvelope):
    """Order submitted to the synthetic venue matching engine."""

    client_order_id: str
    venue_order_id: str | None = None
    etf: str
    side: Side
    price: float | None = Field(default=None, gt=0)
    quantity: int = Field(gt=0)
    order_type: OrderType
    tif: TimeInForce
    agent_id: str
    is_desk: bool = False
    quote_id: str | None = None
    ts: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def limit_orders_need_price(self) -> "Order":
        """Limit orders must carry a price; market orders deliberately do not."""
        if self.order_type is OrderType.LIMIT and self.price is None:
            raise ValueError("LIMIT orders require a price")
        return self


class CancelOrder(EventEnvelope):
    """Cancel request for a resting venue order."""

    client_order_id: str
    venue_order_id: str
    etf: str
    agent_id: str
    ts: datetime = Field(default_factory=utc_now)


class OrderEvent(EventEnvelope):
    """Venue lifecycle event for accepted, filled, cancelled, or rejected orders."""

    venue_order_id: str
    client_order_id: str
    etf: str
    state: OrderState
    reason: str | None = None
    leaves_qty: int = Field(ge=0)
    ts: datetime = Field(default_factory=utc_now)


class BookLevel(VersionedModel):
    """Aggregated quantity and order count at one book price level."""

    price: float = Field(gt=0)
    quantity: int = Field(ge=0)
    order_count: int = Field(ge=0)


class BookSnapshot(EventEnvelope):
    """Top-of-book and depth snapshot for the synthetic venue."""

    etf: str
    bids: tuple[BookLevel, ...]
    asks: tuple[BookLevel, ...]
    ts: datetime = Field(default_factory=utc_now)


class Trade(EventEnvelope):
    """ETF execution entering booking and risk."""

    trade_id: str
    etf: str
    side: Side
    quantity: int = Field(gt=0)
    price: float = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    channel: TradeChannel
    venue: str | None = None
    counterparty_agent_id: str | None = None
    aggressor_side: Side | None = None
    client_id: str | None = None
    rfq_id: str | None = None
    quote_id: str | None = None
    fair_value_at_trade: float = Field(
        gt=0,
        validation_alias=AliasChoices("fair_value_at_trade", "fair_value_at_fill"),
    )
    ts: datetime = Field(default_factory=utc_now)

    @property
    def fair_value_at_fill(self) -> float:
        """Backward-compatible alias used before venue execution existed."""
        return self.fair_value_at_trade

    @property
    def executed_at(self) -> datetime:
        """Backward-compatible execution timestamp alias."""
        return self.ts

    @property
    def notional(self) -> float:
        """Trade notional in listing currency."""
        return self.quantity * self.price
