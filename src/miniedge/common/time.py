"""Clock helpers used to timestamp trading messages consistently."""

from datetime import UTC, datetime


def utc_now() -> datetime:
    """Return an aware UTC timestamp for market, quote, and booking events."""
    return datetime.now(tz=UTC)


def epoch_ms(ts: datetime | None = None) -> int:
    """Convert a timestamp into Unix milliseconds for latency calculations."""
    value = utc_now() if ts is None else ts
    return int(value.timestamp() * 1_000)
