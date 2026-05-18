"""Pricing messages produced by the iNAV and quote engine."""

from datetime import datetime

from pydantic import Field, model_validator

from miniedge.common.time import utc_now
from miniedge.schemas.base import EventEnvelope
from miniedge.schemas.enums import ClientTier, CreationRedemptionAction, Side


class INAVSnapshot(EventEnvelope):
    """Per-share ETF iNAV with basket value and freshness diagnostics."""

    etf: str
    basket_value: float = Field(gt=0)
    inav: float = Field(gt=0)
    cash_component: float
    fx_rate_used: float = Field(gt=0)
    listing_currency: str = Field(min_length=3, max_length=3)
    staleness_ms: int = Field(ge=0)
    constituent_count: int = Field(ge=0)
    expected_constituents: int = Field(gt=0)
    ts: datetime = Field(default_factory=utc_now)

    @property
    def contributing_constituents(self) -> int:
        """Backward-compatible alias for the number of priced basket legs."""
        return self.constituent_count

    @property
    def event_time(self) -> datetime:
        """Backward-compatible event timestamp alias."""
        return self.ts

    @property
    def is_complete(self) -> bool:
        """Whether every basket constituent contributed to this iNAV."""
        return self.constituent_count == self.expected_constituents


class SpreadBreakdown(EventEnvelope):
    """Named terms behind a quote's half-spread and inventory skew."""

    etf: str
    base_spread_bps: float = Field(ge=0)
    volatility_multiplier: float = Field(ge=0)
    size_factor: float = Field(ge=0)
    half_spread: float = Field(ge=0)
    inventory_skew: float
    base_spread_component: float = Field(default=0.0, ge=0)
    vol_component: float = 0.0
    size_component: float = Field(default=0.0, ge=0)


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
    half_spread: float = Field(default=0.0, ge=0)
    base_spread_component: float = Field(default=0.0, ge=0)
    vol_component: float = 0.0
    size_component: float = Field(default=0.0, ge=0)
    inventory_skew: float = 0.0
    spread: SpreadBreakdown | None = None
    valid_until: datetime
    validity_ms: int = Field(gt=0)
    ts: datetime = Field(default_factory=utc_now)

    @property
    def event_time(self) -> datetime:
        """Backward-compatible event timestamp alias."""
        return self.ts

    @model_validator(mode="after")
    def market_must_be_ordered(self) -> "Quote":
        """Reject inverted ETF quotes before they can be streamed."""
        if self.ask < self.bid:
            raise ValueError("quote ask must be greater than or equal to bid")
        return self


class CreationRedemptionSignal(EventEnvelope):
    """AP arbitrage signal when ETF premium or discount clears costs."""

    etf: str
    direction: CreationRedemptionAction
    premium_bps: float
    ap_cost_bps: float = Field(ge=0)
    estimated_edge_bps: float = Field(ge=0)
    inav: float = Field(gt=0)
    tape_price: float = Field(gt=0)
    ts: datetime = Field(default_factory=utc_now)

    @property
    def action(self) -> CreationRedemptionAction:
        """Backward-compatible alias for signal direction."""
        return self.direction

    @property
    def premium_discount(self) -> float:
        """Premium or discount in basis points."""
        return self.premium_bps

    @property
    def estimated_cost(self) -> float:
        """AP creation/redemption cost in basis points."""
        return self.ap_cost_bps

    @property
    def expected_edge(self) -> float:
        """Expected AP arbitrage edge in basis points."""
        return self.estimated_edge_bps

    @property
    def reference_price(self) -> float:
        """ETF tape price used for the AP economics comparison."""
        return self.tape_price

    @property
    def event_time(self) -> datetime:
        """Backward-compatible event timestamp alias."""
        return self.ts


class RFQPriceResult(EventEnvelope):
    """Synchronous RFQ price result produced by the pricing engine."""

    etf: str
    side: Side
    quantity: int = Field(gt=0)
    quoted_price: float = Field(gt=0)
    fair_value: float = Field(gt=0)
    half_spread: float = Field(ge=0)
    size_impact_component: float = Field(ge=0)
    client_tier: ClientTier
    quote_id: str
    validity_ms: int = Field(gt=0)
    ts: datetime = Field(default_factory=utc_now)
