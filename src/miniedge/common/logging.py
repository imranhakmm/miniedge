"""Structured JSON logging for service startup, health, and message flow."""

from __future__ import annotations

import logging
import sys
from typing import Any, cast

import structlog


def configure_logging(level: str = "INFO") -> None:
    """Configure JSON logs so trading events can be traced by correlation id."""
    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=level.upper())
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelName(level.upper())),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str, **bound_values: Any) -> structlog.stdlib.BoundLogger:
    """Return a logger pre-bound with service or component context."""
    logger = structlog.get_logger(name)
    if bound_values:
        return cast(structlog.stdlib.BoundLogger, logger.bind(**bound_values))
    return cast(structlog.stdlib.BoundLogger, logger)
