"""In-process RFQ quote lifecycle store."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from miniedge.schemas import RFQRequest, RFQResponse, RFQStatus


@dataclass
class RFQRecord:
    """Mutable RFQ lifecycle state held by the gateway."""

    request: RFQRequest
    response: RFQResponse
    status: RFQStatus
    trade_id: str | None = None
    fair_value_at_decision: float | None = None

    @property
    def is_terminal(self) -> bool:
        """Whether the RFQ can no longer receive a client decision."""
        return self.status in {
            RFQStatus.ACCEPTED,
            RFQStatus.REJECTED,
            RFQStatus.EXPIRED,
            RFQStatus.LASTLOOK_REJECT,
        }


class RFQStore:
    """Simple in-memory RFQ store used by the gateway and demos."""

    def __init__(self) -> None:
        self._records: dict[str, RFQRecord] = {}

    def add(self, record: RFQRecord) -> None:
        """Store a newly received RFQ record."""
        self._records[record.request.rfq_id] = record

    def get(self, rfq_id: str) -> RFQRecord | None:
        """Return an RFQ record if known."""
        return self._records.get(rfq_id)

    def all(self) -> tuple[RFQRecord, ...]:
        """Return all RFQs in deterministic id order."""
        return tuple(self._records[rfq_id] for rfq_id in sorted(self._records))

    def expirable(self, now: datetime) -> tuple[RFQRecord, ...]:
        """Return live quoted RFQs whose validity window has elapsed."""
        return tuple(
            record
            for record in self._records.values()
            if record.status is RFQStatus.QUOTED and record.response.valid_until_ts <= now
        )
