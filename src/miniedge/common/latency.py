"""Helpers for recording latency stamps on message hops."""

from datetime import datetime

from miniedge.common.time import utc_now
from miniedge.schemas.base import LatencyStamp


def stamp_emitted(hop: str, at: datetime | None = None) -> LatencyStamp:
    """Create a latency stamp when a trading message leaves a component."""
    timestamp = utc_now() if at is None else at
    return LatencyStamp(hop=hop, t_emitted=timestamp)


def mark_received(stamp: LatencyStamp, at: datetime | None = None) -> LatencyStamp:
    """Mark when a downstream component receives a trading message."""
    timestamp = utc_now() if at is None else at
    return stamp.model_copy(update={"t_received": timestamp})


def mark_processed(stamp: LatencyStamp, at: datetime | None = None) -> LatencyStamp:
    """Mark when a downstream component finishes processing a trading message."""
    timestamp = utc_now() if at is None else at
    return stamp.model_copy(update={"t_processed": timestamp})
