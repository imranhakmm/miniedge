"""Enumerations used by the shared trading contracts."""

from enum import StrEnum


class LiquidityTier(StrEnum):
    """ETF liquidity bucket driving base spreads and quote sizes."""

    TIER_1 = "tier_1"
    TIER_2 = "tier_2"
    TIER_3 = "tier_3"


class InstrumentKind(StrEnum):
    """Kind of instrument represented by a market-data tick."""

    CONSTITUENT = "CONSTITUENT"
    ETF = "ETF"
    FX = "FX"


class ClientTier(StrEnum):
    """Client relationship tier used by RFQ spread multipliers."""

    TIER_1 = "tier_1"
    TIER_2 = "tier_2"
    TIER_3 = "tier_3"


class Side(StrEnum):
    """Trading side from the client's perspective."""

    BUY = "BUY"
    SELL = "SELL"


class OrderType(StrEnum):
    """Venue order type."""

    LIMIT = "LIMIT"
    MARKET = "MARKET"


class TimeInForce(StrEnum):
    """Order time-in-force instruction."""

    DAY = "DAY"
    IOC = "IOC"


class OrderState(StrEnum):
    """Venue lifecycle state for an order."""

    ACCEPTED = "ACCEPTED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


class QuoteSide(StrEnum):
    """Side of the market made by the desk."""

    BID = "BID"
    ASK = "ASK"


class TradeChannel(StrEnum):
    """Execution source for a trade entering booking."""

    AMM = "AMM"
    RFQ = "RFQ"


class RFQStatus(StrEnum):
    """Lifecycle state for client quote requests."""

    RECEIVED = "RECEIVED"
    QUOTED = "QUOTED"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    LASTLOOK_REJECT = "LASTLOOK_REJECT"


class RFQAction(StrEnum):
    """Client decision on a live RFQ quote."""

    ACCEPT = "ACCEPT"
    REJECT = "REJECT"


RFQDecision = RFQAction


class BookingStatus(StrEnum):
    """Result of running a trade through booking validation."""

    BOOKED = "BOOKED"
    REJECTED = "REJECTED"


class HedgeType(StrEnum):
    """Hedge representation generated after ETF execution."""

    BASKET = "BASKET"
    FUTURES_PROXY = "FUTURES_PROXY"


class CreationRedemptionAction(StrEnum):
    """Authorised participant arbitrage direction."""

    CREATE = "CREATE"
    REDEEM = "REDEEM"
    NONE = "NONE"
