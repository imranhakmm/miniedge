"""Shared pydantic contracts for every MiniEdge service."""

from miniedge.schemas.base import EventEnvelope, LatencyStamp, VersionedModel
from miniedge.schemas.booking import BookingResult, HedgeInstruction, ValidationResult
from miniedge.schemas.config import (
    ClientConfig,
    ClientRoster,
    InstrumentConfig,
    InstrumentUniverse,
    Settings,
)
from miniedge.schemas.enums import (
    BookingStatus,
    ClientTier,
    CreationRedemptionAction,
    HedgeType,
    InstrumentKind,
    LiquidityTier,
    QuoteSide,
    RFQDecision,
    RFQStatus,
    Side,
    TradeChannel,
)
from miniedge.schemas.marketdata import FxRate, MarketTick
from miniedge.schemas.pricing import (
    CreationRedemptionSignal,
    INAVSnapshot,
    Quote,
    RFQPriceResult,
    SpreadBreakdown,
)
from miniedge.schemas.rfq import RFQDecisionRequest, RFQRequest, RFQResponse
from miniedge.schemas.risk import InventoryState, PositionSnapshot
from miniedge.schemas.trading import Trade

__all__ = [
    "BookingResult",
    "BookingStatus",
    "ClientConfig",
    "ClientRoster",
    "ClientTier",
    "CreationRedemptionAction",
    "CreationRedemptionSignal",
    "EventEnvelope",
    "FxRate",
    "HedgeInstruction",
    "HedgeType",
    "INAVSnapshot",
    "InstrumentConfig",
    "InstrumentKind",
    "InstrumentUniverse",
    "InventoryState",
    "LatencyStamp",
    "LiquidityTier",
    "MarketTick",
    "PositionSnapshot",
    "Quote",
    "QuoteSide",
    "RFQDecision",
    "RFQDecisionRequest",
    "RFQPriceResult",
    "RFQRequest",
    "RFQResponse",
    "RFQStatus",
    "Settings",
    "Side",
    "SpreadBreakdown",
    "Trade",
    "TradeChannel",
    "ValidationResult",
    "VersionedModel",
]
