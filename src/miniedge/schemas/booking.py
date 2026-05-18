"""Booking and hedging result contracts."""

from datetime import datetime

from pydantic import Field

from miniedge.common.time import utc_now
from miniedge.schemas.base import EventEnvelope, VersionedModel
from miniedge.schemas.enums import BookingStatus, HedgeType, Side


class ValidationResult(VersionedModel):
    """Outcome of one booking validation check."""

    check_name: str
    passed: bool
    reason: str | None = None


class BookingResult(EventEnvelope):
    """Booking outcome after ordered trade validation."""

    trade_id: str
    etf: str
    status: BookingStatus
    validation_results: tuple[ValidationResult, ...]
    failed_check: str | None = None
    reason: str | None = None
    booked_ts: datetime = Field(default_factory=utc_now)

    @property
    def rejection_reason(self) -> str | None:
        """Backward-compatible alias for the rejection reason."""
        return self.reason

    @property
    def booked_at(self) -> datetime:
        """Backward-compatible alias for booking timestamp."""
        return self.booked_ts


class HedgeLeg(VersionedModel):
    """One hedge leg generated from ETF execution risk."""

    instrument: str
    side: Side
    quantity: float
    currency: str | None = None


class HedgeInstruction(EventEnvelope):
    """Hedge generated from an ETF trade to neutralise basket risk."""

    hedge_id: str
    parent_trade_id: str
    etf: str
    hedge_type: HedgeType
    legs: tuple[HedgeLeg, ...]
    residual_delta: float
    ts: datetime = Field(default_factory=utc_now)

    @property
    def trade_id(self) -> str:
        """Backward-compatible alias for the parent trade id."""
        return self.parent_trade_id

    @property
    def generated_at(self) -> datetime:
        """Backward-compatible alias for hedge generation time."""
        return self.ts
