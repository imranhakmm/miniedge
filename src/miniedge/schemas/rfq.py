"""RFQ request, response, and decision contracts."""

from datetime import datetime

from pydantic import AliasChoices, Field

from miniedge.common.time import utc_now
from miniedge.schemas.base import EventEnvelope
from miniedge.schemas.enums import RFQAction, RFQStatus, Side


class RFQRequest(EventEnvelope):
    """Client request for a firm ETF price in a given size and direction."""

    rfq_id: str
    client_id: str
    etf: str
    side: Side
    quantity: int = Field(gt=0)
    received_ts: datetime = Field(
        default_factory=utc_now,
        validation_alias=AliasChoices("received_ts", "received_at"),
    )

    @property
    def received_at(self) -> datetime:
        """Backward-compatible alias for the RFQ receive timestamp."""
        return self.received_ts

    def to_fix_lite(self) -> str:
        """Render a compact FIX-style view for interview-friendly inspection."""
        tags = {
            "35": "R",  # QuoteRequest
            "131": self.rfq_id,
            "49": self.client_id,
            "55": self.etf,
            "54": "1" if self.side is Side.BUY else "2",
            "38": str(self.quantity),
            "112": self.correlation_id,
        }
        return "|".join(f"{tag}={value}" for tag, value in tags.items())


class RFQResponse(EventEnvelope):
    """Firm RFQ quote returned to a client for a short validity window."""

    rfq_id: str
    client_id: str | None = None
    etf: str
    side: Side
    quantity: int = Field(gt=0)
    quoted_price: float = Field(ge=0)
    fair_value_at_quote: float = Field(
        ge=0,
        validation_alias=AliasChoices("fair_value_at_quote", "fair_value"),
    )
    status: RFQStatus
    reject_reason: str | None = None
    valid_until_ts: datetime = Field(validation_alias=AliasChoices("valid_until_ts", "valid_until"))
    quote_id: str = ""
    quoted_at: datetime = Field(default_factory=utc_now)

    @property
    def fair_value(self) -> float:
        """Backward-compatible alias for fair value at quote time."""
        return self.fair_value_at_quote

    @property
    def valid_until(self) -> datetime:
        """Backward-compatible alias for RFQ quote expiry."""
        return self.valid_until_ts

    def to_fix_lite(self) -> str:
        """Render a compact FIX-style quote response."""
        tags = {
            "35": "S",  # Quote
            "117": self.rfq_id,
            "49": "MINIEDGE",
            "56": self.client_id,
            "55": self.etf,
            "54": "1" if self.side is Side.BUY else "2",
            "38": str(self.quantity),
            "44": f"{self.quoted_price:.6f}",
            "150": self.status.value,
            "112": self.correlation_id,
        }
        return "|".join(f"{tag}={value}" for tag, value in tags.items())


class RFQDecision(EventEnvelope):
    """Client accept/reject decision on a quoted RFQ."""

    rfq_id: str
    action: RFQAction = Field(validation_alias=AliasChoices("action", "decision"))
    decision_ts: datetime = Field(
        default_factory=utc_now,
        validation_alias=AliasChoices("decision_ts", "decided_at"),
    )

    @property
    def decision(self) -> RFQAction:
        """Backward-compatible alias for the decision action."""
        return self.action

    @property
    def decided_at(self) -> datetime:
        """Backward-compatible alias for the decision timestamp."""
        return self.decision_ts


RFQDecisionRequest = RFQDecision


class RFQOutcome(EventEnvelope):
    """Final or current RFQ lifecycle outcome emitted for blotter inspection."""

    rfq_id: str
    final_status: RFQStatus
    etf: str
    client_id: str
    quoted_price: float = Field(ge=0)
    fair_value_at_quote: float = Field(ge=0)
    fair_value_at_decision: float | None = Field(default=None, gt=0)
    trade_id: str | None = None
    ts: datetime = Field(default_factory=utc_now)
