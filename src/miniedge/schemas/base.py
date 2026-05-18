"""Base schema primitives shared by all trading messages."""

from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, Field

from miniedge.common.ids import new_correlation_id
from miniedge.common.time import utc_now


class VersionedModel(BaseModel):
    """Base model with strict-ish pydantic behaviour for platform contracts."""

    model_config = ConfigDict(extra="forbid", frozen=True, validate_assignment=True)
    schema_version: str = Field(default="1.0", description="Message contract version.")


class LatencyStamp(VersionedModel):
    """Timing record for one hop in a trading workflow."""

    hop: str
    t_emitted: datetime | None = None
    t_received: datetime | None = None
    t_processed: datetime | None = None

    def elapsed_ms(self) -> float | None:
        """Return processing elapsed time when both endpoints are known."""
        if self.t_emitted is None or self.t_processed is None:
            return None
        return (self.t_processed - self.t_emitted).total_seconds() * 1_000.0


class EventEnvelope(VersionedModel):
    """Base event fields used to trace a tick, quote, trade, or booking result."""

    correlation_id: str = Field(default_factory=new_correlation_id)
    created_at: datetime = Field(default_factory=utc_now)
    latency: tuple[LatencyStamp, ...] = Field(default_factory=tuple)

    def with_latency(self, stamp: LatencyStamp) -> Self:
        """Return a copy with one more latency hop appended."""
        return self.model_copy(update={"latency": (*self.latency, stamp)})
