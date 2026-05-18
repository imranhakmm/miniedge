"""Bus-driven synthetic venue service built on the matching engine."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass

from miniedge.amm.matching import Fill, LimitOrderBook, MatchResult
from miniedge.bus import AbstractBus
from miniedge.bus.topics import (
    PRICING_QUOTES,
    TRADES,
    VENUE_BOOK,
    VENUE_CANCELS,
    VENUE_EVENTS,
    VENUE_ORDERS,
)
from miniedge.common.latency import stamp_emitted
from miniedge.common.logging import get_logger
from miniedge.schemas import (
    BookSnapshot,
    CancelOrder,
    Order,
    OrderEvent,
    OrderState,
    Quote,
    Settings,
    Trade,
    TradeChannel,
)
from miniedge.schemas.config import InstrumentConfig, InstrumentUniverse


@dataclass(frozen=True)
class VenueApplyResult:
    """Synchronous venue outputs produced by one order or cancel."""

    events: tuple[OrderEvent, ...] = ()
    trades: tuple[Trade, ...] = ()
    snapshots: tuple[BookSnapshot, ...] = ()


class VenueSimulator:
    """Synthetic exchange venue with one price-time book per ETF."""

    def __init__(
        self,
        bus: AbstractBus | None,
        instruments: InstrumentUniverse,
        settings: Settings,
        *,
        venue_name: str = "MINI-X",
    ) -> None:
        self._bus = bus
        self._settings = settings
        self._venue_name = venue_name
        self._instruments = {instrument.symbol: instrument for instrument in instruments.instruments}
        self._books = {symbol: LimitOrderBook(symbol) for symbol in self._instruments}
        self._latest_fair_values: dict[str, float] = {}
        self._order_sequence = 0
        self._trade_sequence = 0
        self._tasks: list[asyncio.Task[None]] = []
        self._logger = get_logger("miniedge.venue", service="venue")

    def book(self, etf: str) -> LimitOrderBook:
        """Return one venue book for tests and diagnostics."""
        return self._books[etf]

    def submit_order(self, order: Order) -> VenueApplyResult:
        """Validate, assign venue id, match, and convert desk fills into trades."""
        instrument = self._instruments.get(order.etf)
        venue_order_id = order.venue_order_id or self._next_venue_order_id(order.etf)
        accepted_order = order.model_copy(update={"venue_order_id": venue_order_id})
        if instrument is None:
            return VenueApplyResult(
                events=(
                    self._event(
                        accepted_order,
                        OrderState.REJECTED,
                        leaves_qty=order.quantity,
                        reason="unknown instrument",
                    ),
                )
            )
        if order.quantity <= 0:
            return VenueApplyResult(
                events=(
                    self._event(
                        accepted_order,
                        OrderState.REJECTED,
                        leaves_qty=order.quantity,
                        reason="non-positive quantity",
                    ),
                )
            )
        match = self._books[order.etf].submit(accepted_order)
        events = [self._event(accepted_order, OrderState.ACCEPTED, leaves_qty=order.quantity)]
        events.extend(self._events_from_match(match))
        trades = tuple(self._trades_from_fills(match.fills, instrument))
        snapshot = self._books[order.etf].snapshot(
            self._settings.amm.book_depth,
            accepted_order.ts,
            accepted_order.correlation_id,
        )
        return VenueApplyResult(events=tuple(events), trades=trades, snapshots=(snapshot,))

    def cancel_order(self, cancel: CancelOrder) -> VenueApplyResult:
        """Remove a resting order and publish a cancel event plus fresh snapshot."""
        book = self._books.get(cancel.etf)
        if book is None:
            return VenueApplyResult(
                events=(
                    OrderEvent(
                        venue_order_id=cancel.venue_order_id,
                        client_order_id=cancel.client_order_id,
                        etf=cancel.etf,
                        state=OrderState.REJECTED,
                        reason="unknown instrument",
                        leaves_qty=0,
                        ts=cancel.ts,
                        correlation_id=cancel.correlation_id,
                    ),
                )
            )
        removed = book.cancel(cancel.venue_order_id)
        if removed is None:
            event = OrderEvent(
                venue_order_id=cancel.venue_order_id,
                client_order_id=cancel.client_order_id,
                etf=cancel.etf,
                state=OrderState.REJECTED,
                reason="order not found",
                leaves_qty=0,
                ts=cancel.ts,
                correlation_id=cancel.correlation_id,
            )
        else:
            event = OrderEvent(
                venue_order_id=cancel.venue_order_id,
                client_order_id=cancel.client_order_id,
                etf=cancel.etf,
                state=OrderState.CANCELLED,
                reason=None,
                leaves_qty=removed.remaining_quantity,
                ts=cancel.ts,
                correlation_id=cancel.correlation_id,
            )
        snapshot = book.snapshot(self._settings.amm.book_depth, cancel.ts, cancel.correlation_id)
        return VenueApplyResult(events=(event,), snapshots=(snapshot,))

    def update_quote_fair_value(self, quote: Quote) -> None:
        """Store latest fair value so venue trades can be stamped at fill time."""
        self._latest_fair_values[quote.etf] = quote.fair_value

    async def start(self) -> None:
        """Start bus consumers for orders, cancels, and quote fair values."""
        if self._bus is None:
            raise RuntimeError("venue has no bus")
        self._logger.info("venue_starting", venue=self._venue_name)
        self._tasks = [
            asyncio.create_task(self._consume_orders()),
            asyncio.create_task(self._consume_cancels()),
            asyncio.create_task(self._consume_quotes()),
        ]

    async def stop(self) -> None:
        """Cancel venue bus consumers."""
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            try:
                await task
            except asyncio.CancelledError:
                continue
        self._tasks.clear()
        self._logger.info("venue_stopped", venue=self._venue_name)

    async def publish_result(self, result: VenueApplyResult) -> None:
        """Publish venue events, trades, and book snapshots."""
        if self._bus is None:
            return
        for event in result.events:
            await self._bus.publish(VENUE_EVENTS, event)
        for trade in result.trades:
            await self._bus.publish(TRADES, trade)
        for snapshot in result.snapshots:
            await self._bus.publish(VENUE_BOOK, snapshot)

    async def _consume_orders(self) -> None:
        assert self._bus is not None
        async for order in self._bus.subscribe(VENUE_ORDERS, Order):
            await self._sleep_latency()
            await self.publish_result(self.submit_order(order))

    async def _consume_cancels(self) -> None:
        assert self._bus is not None
        async for cancel in self._bus.subscribe(VENUE_CANCELS, CancelOrder):
            await self._sleep_latency()
            await self.publish_result(self.cancel_order(cancel))

    async def _consume_quotes(self) -> None:
        assert self._bus is not None
        async for quote in self._bus.subscribe(PRICING_QUOTES, Quote):
            self.update_quote_fair_value(quote)

    async def _sleep_latency(self) -> None:
        if self._settings.amm.venue_latency_ms > 0:
            await asyncio.sleep(self._settings.amm.venue_latency_ms / 1_000.0)

    def _events_from_match(self, match: MatchResult) -> tuple[OrderEvent, ...]:
        events: list[OrderEvent] = []
        for fill in match.fills:
            passive_state = (
                OrderState.FILLED
                if fill.passive_leaves_qty == 0
                else OrderState.PARTIALLY_FILLED
            )
            events.append(
                self._event(
                    fill.passive_order,
                    passive_state,
                    leaves_qty=fill.passive_leaves_qty,
                    reason="passive fill",
                )
            )
        if match.fills:
            if match.incoming_leaves_qty == 0:
                incoming_state = OrderState.FILLED
            else:
                incoming_state = OrderState.PARTIALLY_FILLED
            events.append(
                self._event(
                    match.incoming_order,
                    incoming_state,
                    leaves_qty=match.incoming_leaves_qty,
                    reason="aggressor fill",
                )
            )
        if match.incoming_leaves_qty > 0 and match.resting_order is None:
            events.append(
                self._event(
                    match.incoming_order,
                    OrderState.CANCELLED,
                    leaves_qty=match.incoming_leaves_qty,
                    reason="unfilled residual cancelled",
                )
            )
        return tuple(events)

    def _trades_from_fills(
        self, fills: Iterable[Fill], instrument: InstrumentConfig
    ) -> Iterable[Trade]:
        for fill in fills:
            desk_order = _desk_order(fill)
            if desk_order is None:
                continue
            counterparty = (
                fill.aggressor_order
                if desk_order.venue_order_id == fill.passive_order.venue_order_id
                else fill.passive_order
            )
            self._trade_sequence += 1
            fair_value = self._latest_fair_values.get(instrument.symbol, fill.price)
            yield Trade(
                trade_id=f"TRD-{self._venue_name}-{self._trade_sequence:08d}",
                etf=instrument.symbol,
                side=desk_order.side,
                quantity=fill.quantity,
                price=fill.price,
                currency=instrument.listing_currency,
                channel=TradeChannel.AMM,
                venue=self._venue_name,
                counterparty_agent_id=counterparty.agent_id,
                aggressor_side=fill.aggressor_side,
                quote_id=desk_order.quote_id,
                fair_value_at_trade=fair_value,
                ts=fill.ts,
                correlation_id=desk_order.correlation_id,
                latency=(stamp_emitted("venue.trade", at=fill.ts),),
            )

    def _event(
        self,
        order: Order,
        state: OrderState,
        *,
        leaves_qty: int,
        reason: str | None = None,
    ) -> OrderEvent:
        return OrderEvent(
            venue_order_id=order.venue_order_id or "",
            client_order_id=order.client_order_id,
            etf=order.etf,
            state=state,
            reason=reason,
            leaves_qty=max(0, leaves_qty),
            ts=order.ts,
            correlation_id=order.correlation_id,
            latency=(stamp_emitted("venue.event", at=order.ts),),
        )

    def _next_venue_order_id(self, etf: str) -> str:
        self._order_sequence += 1
        return f"{self._venue_name}-{etf}-{self._order_sequence:08d}"


def _desk_order(fill: Fill) -> Order | None:
    if fill.passive_order.is_desk:
        return fill.passive_order
    if fill.aggressor_order.is_desk:
        return fill.aggressor_order
    return None
