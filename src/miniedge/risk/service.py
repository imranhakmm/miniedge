"""Risk service that closes the inventory-skew feedback loop."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime

from miniedge.bus import AbstractBus
from miniedge.bus.topics import (
    BOOKING_RESULTS,
    PRICING_INAV,
    PRICING_QUOTES,
    RISK_DESK,
    RISK_INVENTORY,
    RISK_PNL,
    RISK_POSITIONS,
    TRADES,
)
from miniedge.common.logging import get_logger
from miniedge.common.time import utc_now
from miniedge.marketdata.model import derive_beta
from miniedge.refdata import ReferenceData
from miniedge.risk.pnl import PnLAttributor
from miniedge.risk.positions import PositionKeeper, PositionState
from miniedge.schemas import (
    BookingResult,
    BookingStatus,
    DeskRiskSnapshot,
    INAVSnapshot,
    InventoryState,
    PnLBreakdown,
    Position,
    Quote,
    Settings,
    Trade,
)


@dataclass(frozen=True)
class RiskUpdate:
    """Risk messages emitted after a booked trade or mark update."""

    position: Position | None = None
    inventory: InventoryState | None = None
    pnl: PnLBreakdown | None = None
    desk: DeskRiskSnapshot | None = None


class RiskService:
    """Consumes booked trades, maintains positions/P&L, and publishes inventory."""

    def __init__(
        self,
        bus: AbstractBus | None,
        refdata: ReferenceData,
        settings: Settings,
        *,
        seed: int,
    ) -> None:
        self._bus = bus
        self._refdata = refdata
        self._settings = settings
        self._seed = seed
        self._positions = PositionKeeper()
        self._pnl = PnLAttributor(settings.risk.markout_horizon_steps)
        self._trade_cache: dict[str, Trade] = {}
        self._pending_bookings: dict[str, BookingResult] = {}
        self._tasks: list[asyncio.Task[None]] = []
        self._logger = get_logger("miniedge.risk", service="risk")

    @property
    def positions(self) -> tuple[PositionState, ...]:
        """Return current mutable position states for demos/tests."""
        return self._positions.all()

    def cache_trade(self, trade: Trade) -> None:
        """Remember a trade until booking confirms it."""
        self._trade_cache[trade.trade_id] = trade

    def process_booking_result(self, result: BookingResult) -> RiskUpdate:
        """Process booked trades only and publish inventory state."""
        if result.status is not BookingStatus.BOOKED:
            return RiskUpdate(desk=self._desk_snapshot(result.correlation_id))
        trade = self._trade_cache.get(result.trade_id)
        if trade is None:
            self._pending_bookings[result.trade_id] = result
            self._logger.warning("missing_trade_for_booking", trade_id=result.trade_id)
            return RiskUpdate(desk=self._desk_snapshot(result.correlation_id))
        state = self._positions.apply_trade(trade)
        self._pnl.record_trade(trade)
        return self._messages_for_state(state, trade.correlation_id)

    def update_mark(self, etf: str, mark_price: float, correlation_id: str) -> RiskUpdate:
        """Update mark price and refresh P&L/desk risk."""
        state = self._positions.mark(etf, mark_price, self._positions.get(etf).ts or _safe_now())
        self._pnl.mark(etf, mark_price)
        return self._mark_messages_for_state(state, correlation_id)

    def inventory_state(self, etf: str, correlation_id: str, *, warn: bool = True) -> InventoryState:
        """Compute signed, clamped inventory utilisation for one ETF."""
        instrument = self._refdata.get_instrument(etf)
        state = self._positions.get(etf)
        utilisation = clamp(state.net_qty / instrument.inventory_limit, -1.0, 1.0)
        if warn and abs(utilisation) >= self._settings.risk.soft_utilisation_limit:
            self._logger.warning(
                "inventory_soft_limit",
                etf=etf,
                utilisation=utilisation,
                limit=self._settings.risk.soft_utilisation_limit,
            )
        return InventoryState(
            etf=etf,
            net_qty=state.net_qty,
            limit=instrument.inventory_limit,
            utilisation=utilisation,
            inventory_skew=utilisation,
            ts=state.ts or _safe_now(),
            correlation_id=correlation_id,
        )

    async def start(self) -> None:
        """Start bus consumers for trades, booking results, and marks."""
        if self._bus is None:
            raise RuntimeError("risk service has no bus")
        self._logger.info("risk_starting")
        self._tasks = [
            asyncio.create_task(self._consume_trades()),
            asyncio.create_task(self._consume_booking_results()),
            asyncio.create_task(self._consume_quotes()),
            asyncio.create_task(self._consume_inav()),
        ]

    async def stop(self) -> None:
        """Cancel risk bus consumers."""
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            try:
                await task
            except asyncio.CancelledError:
                continue
        self._tasks.clear()
        self._logger.info("risk_stopped")

    async def publish_update(self, update: RiskUpdate) -> None:
        """Publish risk messages from one update."""
        if self._bus is None:
            return
        if update.position is not None:
            await self._bus.publish(RISK_POSITIONS, update.position)
        if update.inventory is not None:
            await self._bus.publish(RISK_INVENTORY, update.inventory)
        if update.pnl is not None:
            await self._bus.publish(RISK_PNL, update.pnl)
        if update.desk is not None:
            await self._bus.publish(RISK_DESK, update.desk)

    async def _consume_trades(self) -> None:
        assert self._bus is not None
        async for trade in self._bus.subscribe(TRADES, Trade):
            self.cache_trade(trade)
            pending = self._pending_bookings.pop(trade.trade_id, None)
            if pending is not None:
                await self.publish_update(self.process_booking_result(pending))

    async def _consume_booking_results(self) -> None:
        assert self._bus is not None
        async for result in self._bus.subscribe(BOOKING_RESULTS, BookingResult):
            await self.publish_update(self.process_booking_result(result))

    async def _consume_quotes(self) -> None:
        assert self._bus is not None
        async for quote in self._bus.subscribe(PRICING_QUOTES, Quote):
            await self.publish_update(self.update_mark(quote.etf, quote.fair_value, quote.correlation_id))

    async def _consume_inav(self) -> None:
        assert self._bus is not None
        async for snapshot in self._bus.subscribe(PRICING_INAV, INAVSnapshot):
            await self.publish_update(self.update_mark(snapshot.etf, snapshot.inav, snapshot.correlation_id))

    def _messages_for_state(self, state: PositionState, correlation_id: str) -> RiskUpdate:
        position = state.snapshot(correlation_id=correlation_id)
        inventory = self.inventory_state(state.etf, correlation_id)
        pnl = self._pnl.breakdown(
            etf=state.etf,
            realised_pnl=state.realised_pnl,
            unrealised_pnl=state.unrealised_pnl,
            correlation_id=correlation_id,
        )
        desk = self._desk_snapshot(correlation_id)
        return RiskUpdate(position=position, inventory=inventory, pnl=pnl, desk=desk)

    def _mark_messages_for_state(self, state: PositionState, correlation_id: str) -> RiskUpdate:
        position = state.snapshot(correlation_id=correlation_id)
        pnl = self._pnl.breakdown(
            etf=state.etf,
            realised_pnl=state.realised_pnl,
            unrealised_pnl=state.unrealised_pnl,
            correlation_id=correlation_id,
        )
        desk = self._desk_snapshot(correlation_id)
        return RiskUpdate(position=position, pnl=pnl, desk=desk)

    def _desk_snapshot(self, correlation_id: str) -> DeskRiskSnapshot:
        total_realised = 0.0
        total_unrealised = 0.0
        gross_exposure = 0.0
        net_exposure = 0.0
        worst_etf: str | None = None
        worst_utilisation = 0.0
        basket_risk = 0.0
        for state in self._positions.all():
            exposure = state.net_qty * state.mark_price
            total_realised += state.realised_pnl
            total_unrealised += state.unrealised_pnl
            gross_exposure += abs(exposure)
            net_exposure += exposure
            utilisation = abs(self.inventory_state(state.etf, correlation_id, warn=False).utilisation)
            if utilisation > worst_utilisation:
                worst_utilisation = utilisation
                worst_etf = state.etf
            basket_risk += exposure * self._aggregate_beta(state.etf)
        return DeskRiskSnapshot(
            total_realised_pnl=total_realised,
            total_unrealised_pnl=total_unrealised,
            gross_exposure=gross_exposure,
            net_exposure=net_exposure,
            worst_etf=worst_etf,
            basket_risk=basket_risk,
            correlation_id=correlation_id,
        )

    def _aggregate_beta(self, etf: str) -> float:
        instrument = self._refdata.get_instrument(etf)
        weighted_beta = 0.0
        total_notional = 0.0
        for leg in instrument.basket:
            notional = leg.initial_price * leg.shares_per_unit
            weighted_beta += derive_beta(leg.ticker, self._settings, self._seed) * notional
            total_notional += notional
        if total_notional == 0.0:
            return 1.0
        return weighted_beta / total_notional


def clamp(value: float, lower: float, upper: float) -> float:
    """Clamp a numeric value inside inclusive bounds."""
    return min(max(value, lower), upper)


def _safe_now() -> datetime:
    return utc_now()
