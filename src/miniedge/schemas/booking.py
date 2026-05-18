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
    rejection_reason: str | None = None
    booked_at: datetime = Field(default_factory=utc_now)


class HedgeInstruction(EventEnvelope):
    """Hedge generated from an ETF trade to neutralise basket risk."""

    hedge_id: str
    trade_id: str
    etf: str
    hedge_type: HedgeType
    side: Side
    quantity: int = Field(gt=0)
    legs: tuple[str, ...]
    generated_at: datetime = Field(default_factory=utc_now)
