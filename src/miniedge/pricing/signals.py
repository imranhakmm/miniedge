"""Creation/redemption AP economics."""

from datetime import datetime

from miniedge.schemas import CreationRedemptionAction, CreationRedemptionSignal, Settings
from miniedge.schemas.base import LatencyStamp
from miniedge.schemas.config import InstrumentConfig


def compute_creation_redemption_signal(
    *,
    instrument: InstrumentConfig,
    inav: float,
    tape_mid: float,
    settings: Settings,
    ts: datetime,
    correlation_id: str,
    latency: tuple[LatencyStamp, ...],
) -> CreationRedemptionSignal:
    """Compare ETF tape price to iNAV and return AP create/redeem economics."""
    premium_bps = 10_000.0 * (tape_mid - inav) / inav
    fee_bps = (
        instrument.ap_creation_fee_bps
        if premium_bps >= 0.0
        else instrument.ap_redemption_fee_bps
    )
    ap_cost_bps = fee_bps + settings.spread.basket_execution_cost_bps
    if premium_bps > ap_cost_bps:
        direction = CreationRedemptionAction.CREATE
        estimated_edge_bps = premium_bps - ap_cost_bps
    elif premium_bps < -ap_cost_bps:
        direction = CreationRedemptionAction.REDEEM
        estimated_edge_bps = -premium_bps - ap_cost_bps
    else:
        direction = CreationRedemptionAction.NONE
        estimated_edge_bps = 0.0
    return CreationRedemptionSignal(
        etf=instrument.symbol,
        direction=direction,
        premium_bps=premium_bps,
        ap_cost_bps=ap_cost_bps,
        estimated_edge_bps=estimated_edge_bps,
        inav=inav,
        tape_price=tape_mid,
        ts=ts,
        correlation_id=correlation_id,
        latency=latency,
    )
