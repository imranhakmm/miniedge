"""Booking service consuming trades, validating, persisting, and hedging."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from miniedge.booking.hedging import HedgeGenerator
from miniedge.booking.store import BookingStore
from miniedge.booking.validation import ValidationChain, ValidationContext
from miniedge.bus import AbstractBus
from miniedge.bus.topics import BOOKING_RESULTS, HEDGE_INSTRUCTIONS, PRICING_QUOTES, TRADES
from miniedge.common.latency import stamp_emitted
from miniedge.common.logging import get_logger
from miniedge.refdata import ReferenceData
from miniedge.schemas import BookingResult, BookingStatus, HedgeInstruction, Quote, Settings, Trade


@dataclass(frozen=True)
class BookingProcessResult:
    """Outputs produced by processing one trade through booking."""

    booking_result: BookingResult
    hedge_instruction: HedgeInstruction | None


class BookingService:
    """Runs every trade through validation, persistence, and hedge generation."""

    def __init__(
        self,
        bus: AbstractBus | None,
        refdata: ReferenceData,
        settings: Settings,
        store: BookingStore,
        *,
        validation_chain: ValidationChain | None = None,
    ) -> None:
        self._bus = bus
        self._refdata = refdata
        self._settings = settings
        self._store = store
        self._validation_chain = validation_chain or ValidationChain()
        self._hedges = HedgeGenerator(refdata, settings)
        self._seen_trade_ids: set[str] = set()
        self._latest_fair_values: dict[str, float] = {}
        self._tasks: list[asyncio.Task[None]] = []
        self._logger = get_logger("miniedge.booking", service="booking")

    @property
    def seen_trade_ids(self) -> set[str]:
        """Return processed trade ids for tests."""
        return set(self._seen_trade_ids)

    def update_fair_value(self, quote: Quote) -> None:
        """Store latest fair value for fat-finger validation."""
        self._latest_fair_values[quote.etf] = quote.fair_value

    def process_trade(self, trade: Trade) -> BookingProcessResult:
        """Validate, persist, and hedge one trade synchronously."""
        context = ValidationContext(
            refdata=self._refdata,
            settings=self._settings,
            seen_trade_ids=set(self._seen_trade_ids) | _booked_ids(self._store, trade.trade_id),
            latest_fair_values=self._latest_fair_values,
        )
        validation_results = self._validation_chain.validate(trade, context)
        failed = next((result for result in validation_results if not result.passed), None)
        if failed is not None:
            booking_result = BookingResult(
                trade_id=trade.trade_id,
                etf=trade.etf,
                status=BookingStatus.REJECTED,
                validation_results=validation_results,
                failed_check=failed.check_name,
                reason=failed.reason,
                booked_ts=trade.ts,
                correlation_id=trade.correlation_id,
                latency=(stamp_emitted("booking.rejected", at=trade.ts),),
            )
            self._store.insert_exception(
                trade=trade,
                failed_check=failed.check_name,
                reason=failed.reason or "validation failed",
                payload_json=booking_result.model_dump_json(),
            )
            self._seen_trade_ids.add(trade.trade_id)
            return BookingProcessResult(booking_result=booking_result, hedge_instruction=None)
        self._store.insert_trade(trade)
        self._seen_trade_ids.add(trade.trade_id)
        hedge = self._hedges.generate(trade)
        self._store.insert_hedge(hedge)
        booking_result = BookingResult(
            trade_id=trade.trade_id,
            etf=trade.etf,
            status=BookingStatus.BOOKED,
            validation_results=validation_results,
            booked_ts=trade.ts,
            correlation_id=trade.correlation_id,
            latency=(stamp_emitted("booking.booked", at=trade.ts),),
        )
        return BookingProcessResult(booking_result=booking_result, hedge_instruction=hedge)

    async def start(self) -> None:
        """Start bus consumers for trades and fair-value marks."""
        if self._bus is None:
            raise RuntimeError("booking service has no bus")
        self._logger.info("booking_starting")
        self._tasks = [
            asyncio.create_task(self._consume_trades()),
            asyncio.create_task(self._consume_quotes()),
        ]

    async def stop(self) -> None:
        """Stop booking consumers."""
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            try:
                await task
            except asyncio.CancelledError:
                continue
        self._tasks.clear()
        self._logger.info("booking_stopped")

    async def publish_result(self, result: BookingProcessResult) -> None:
        """Publish booking results and hedge instructions."""
        if self._bus is None:
            return
        await self._bus.publish(BOOKING_RESULTS, result.booking_result)
        if result.hedge_instruction is not None:
            await self._bus.publish(HEDGE_INSTRUCTIONS, result.hedge_instruction)

    async def _consume_trades(self) -> None:
        assert self._bus is not None
        async for trade in self._bus.subscribe(TRADES, Trade):
            await self.publish_result(self.process_trade(trade))

    async def _consume_quotes(self) -> None:
        assert self._bus is not None
        async for quote in self._bus.subscribe(PRICING_QUOTES, Quote):
            self.update_fair_value(quote)


def _booked_ids(store: BookingStore, trade_id: str) -> set[str]:
    return {trade_id} if store.trade_exists(trade_id) else set()
