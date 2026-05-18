"""Correlation and entity identifier helpers."""

from uuid import uuid4


def new_correlation_id(prefix: str = "cid") -> str:
    """Create a correlation id that can follow one trading workflow end to end."""
    return f"{prefix}-{uuid4().hex}"
