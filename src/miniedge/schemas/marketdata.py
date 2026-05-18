"""Market data messages published by the synthetic feed service."""

from datetime import datetime

from pydantic import Field, model_validator

from miniedge.common.time import utc_now
from miniedge.schemas.base import EventEnvelope


class MarketTick(EventEnvelope):
    """Synthetic constituent quote tick used to revalue ETF baskets."""

    ticker: str
    bid: float = Field(gt=0)
    ask: float = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    event_time: datetime = Field(default_factory=utc_now)

    @property
    def mid(self) -> float:
        """Mid price used by iNAV valuation."""
        return (self.bid + self.ask) / 2.0

    @model_validator(mode="after")
    def ask_must_not_cross_bid(self) -> "MarketTick":
        """Reject crossed constituent ticks before they contaminate iNAV."""
        if self.ask < self.bid:
            raise ValueError("ask must be greater than or equal to bid")
        return self


class FxRate(EventEnvelope):
    """Synthetic FX mid rate converting basket currency into ETF listing currency."""

    base_currency: str = Field(min_length=3, max_length=3)
    quote_currency: str = Field(min_length=3, max_length=3)
    rate: float = Field(gt=0)
    event_time: datetime = Field(default_factory=utc_now)

    @property
    def pair(self) -> str:
        """Return the conventional FX pair name."""
        return f"{self.base_currency}{self.quote_currency}"
