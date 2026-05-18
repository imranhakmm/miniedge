"""RFQ request, response, and decision contracts."""

from datetime import datetime

from pydantic import Field

from miniedge.common.time import utc_now
from miniedge.schemas.base import EventEnvelope
from miniedge.schemas.enums import RFQDecision, RFQStatus, Side


class RFQRequest(EventEnvelope):
    """Client request for a firm ETF price in a given size and direction."""

    rfq_id: str
    client_id: str
    etf: str
    side: Side
    quantity: int = Field(gt=0)
    received_at: datetime = Field(default_factory=utc_now)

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
    client_id: str
    etf: str
    side: Side
    quantity: int = Field(gt=0)
    quoted_price: float = Field(gt=0)
    fair_value: float = Field(gt=0)
    status: RFQStatus
    valid_until: datetime
    quoted_at: datetime = Field(default_factory=utc_now)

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


class RFQDecisionRequest(EventEnvelope):
    """Client accept/reject decision on a quoted RFQ."""

    rfq_id: str
    decision: RFQDecision
    decided_at: datetime = Field(default_factory=utc_now)
