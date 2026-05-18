"""Hedge instruction generation for booked ETF trades."""

from __future__ import annotations

from miniedge.refdata import ReferenceData
from miniedge.schemas import HedgeInstruction, HedgeLeg, HedgeType, Settings, Side, Trade


class HedgeGenerator:
    """Generate basket or futures-proxy hedge instructions for ETF trades."""

    def __init__(self, refdata: ReferenceData, settings: Settings) -> None:
        self._refdata = refdata
        self._settings = settings
        self._sequence = 0

    def generate(self, trade: Trade) -> HedgeInstruction:
        """Create a hedge that offsets the desk's ETF risk."""
        self._sequence += 1
        hedge_type = self._settings.booking.hedge_mode
        hedge_side = Side.SELL if trade.side is Side.BUY else Side.BUY
        legs: tuple[HedgeLeg, ...]
        if hedge_type is HedgeType.FUTURES_PROXY:
            legs = (
                HedgeLeg(
                    instrument=f"FUT-{trade.etf}",
                    side=hedge_side,
                    quantity=float(trade.quantity),
                    currency=trade.currency,
                ),
            )
            residual_delta = 0.05
        else:
            instrument = self._refdata.get_instrument(trade.etf)
            unit_fraction = trade.quantity / instrument.creation_unit_size
            legs = tuple(
                HedgeLeg(
                    instrument=leg.ticker,
                    side=hedge_side,
                    quantity=leg.shares_per_unit * unit_fraction,
                    currency=leg.currency,
                )
                for leg in instrument.basket
            )
            residual_delta = 0.0
        return HedgeInstruction(
            hedge_id=f"HEDGE-{self._sequence:08d}",
            parent_trade_id=trade.trade_id,
            etf=trade.etf,
            hedge_type=hedge_type,
            legs=legs,
            residual_delta=residual_delta,
            ts=trade.ts,
            correlation_id=trade.correlation_id,
        )
