"""Pricing messages produced by the iNAV and quote engine."""

from datetime import datetime

from pydantic import Field, model_validator

from miniedge.common.time import utc_now
from miniedge.schemas.base import EventEnvelope
from miniedge.schemas.enums import CreationRedemptionAction


class INAVSnapshot(EventEnvelope):
    """Per-share ETF iNAV with basket value and freshness diagnostics."""

    etf: str
    basket_value: float = Field(gt=0)
    inav: float = Field(gt=0)
    listing_currency: str = Field(min_length=3, max_length=3)
    staleness_ms: int = Field(ge=0)
    contributing_constituents: int = Field(ge=0)
    expected_constituents: int = Field(gt=0)
    event_time: datetime = Field(default_factory=utc_now)

    @property
    def is_complete(self) -> bool:
        """Whether every basket constituent contributed to this iNAV."""
        return self.contributing_constituents == self.expected_constituents


class SpreadBreakdown(EventEnvelope):
    """Named terms behind a quote's half-spread and inventory skew."""

    etf: str
    base_spread_bps: float = Field(ge=0)
    volatility_multiplier: float = Field(ge=0)
    size_factor: float = Field(ge=0)
    half_spread: float = Field(ge=0)
    inventory_skew: float


class Quote(EventEnvelope):
    """Two-way ETF quote streamed to a venue and shown on the Edge Board."""

    quote_id: str
    etf: str
    bid: float = Field(gt=0)
    ask: float = Field(gt=0)
    bid_size: int = Field(gt=0)
    ask_size: int = Field(gt=0)
    fair_value: float = Field(gt=0)
    inav: float = Field(gt=0)
    premium_discount: float
    staleness_ms: int = Field(ge=0)
    spread: SpreadBreakdown
    valid_until: datetime
    validity_ms: int = Field(gt=0)
    event_time: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def market_must_be_ordered(self) -> "Quote":
        """Reject inverted ETF quotes before they can be streamed."""
        if self.ask < self.bid:
            raise ValueError("quote ask must be greater than or equal to bid")
        return self


class CreationRedemptionSignal(EventEnvelope):
    """AP arbitrage signal when ETF premium or discount clears costs."""

    etf: str
    action: CreationRedemptionAction
    premium_discount: float
    estimated_cost: float = Field(ge=0)
    expected_edge: float
    inav: float = Field(gt=0)
    reference_price: float = Field(gt=0)
    event_time: datetime = Field(default_factory=utc_now)
