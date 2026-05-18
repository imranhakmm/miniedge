"""Trade validation, booking, and hedge-generation package."""

from miniedge.booking.hedging import HedgeGenerator
from miniedge.booking.service import BookingProcessResult, BookingService
from miniedge.booking.store import BookingStore
from miniedge.booking.validation import (
    CounterpartyKnown,
    CurrencySettlementConsistency,
    DuplicateTradeId,
    FatFingerPriceBand,
    InstrumentKnownAndActive,
    MaxClipSize,
    PositiveQuantity,
    ValidationChain,
    ValidationContext,
)

__all__ = [
    "BookingProcessResult",
    "BookingService",
    "BookingStore",
    "CounterpartyKnown",
    "CurrencySettlementConsistency",
    "DuplicateTradeId",
    "FatFingerPriceBand",
    "HedgeGenerator",
    "InstrumentKnownAndActive",
    "MaxClipSize",
    "PositiveQuantity",
    "ValidationChain",
    "ValidationContext",
]
