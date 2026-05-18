"""AMM quoting service that posts pricing quotes into the venue."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta

from miniedge.bus import AbstractBus
from miniedge.bus.topics import PRICING_QUOTES, VENUE_CANCELS, VENUE_EVENTS, VENUE_ORDERS
from miniedge.common.latency import stamp_emitted
from miniedge.common.logging import get_logger
from miniedge.common.time import utc_now
from miniedge.schemas import (
    CancelOrder,
    Order,
    OrderEvent,
    OrderState,
    OrderType,
    Quote,
    Settings,
    Side,
    TimeInForce,
)


@dataclass(frozen=True)
class LiveDeskOrder:
    """Desk order currently believed to be resting at the venue."""

    etf: str
    side: Side
    client_order_id: str
    venue_order_id: str
    quote_id: str
    expires_at: datetime


class AMMQuotingService:
    """Converts pricing quotes into venue limit orders and lifecycle cancels."""

    def __init__(self, bus: AbstractBus, settings: Settings, *, agent_id: str = "AMM_DESK") -> None:
        self._bus = bus
        self._settings = settings
        self._agent_id = agent_id
        self._sequence = 0
        self._live_orders: dict[str, dict[Side, LiveDeskOrder]] = {}
        self._pending: dict[str, tuple[str, Side, str, datetime]] = {}
        self._tasks: list[asyncio.Task[None]] = []
        self._logger = get_logger("miniedge.amm", service="amm")

    @property
    def live_orders(self) -> dict[str, dict[Side, LiveDeskOrder]]:
        """Return live desk order state for tests and diagnostics."""
        return {etf: dict(orders) for etf, orders in self._live_orders.items()}

    async def start(self) -> None:
        """Start quote, venue-event, and stale-quote consumers."""
        self._logger.info("amm_starting", agent_id=self._agent_id)
        self._tasks = [
            asyncio.create_task(self._consume_quotes()),
            asyncio.create_task(self._consume_events()),
            asyncio.create_task(self._stale_quote_puller()),
        ]

    async def stop(self) -> None:
        """Cancel AMM consumers during graceful shutdown."""
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            try:
                await task
            except asyncio.CancelledError:
                continue
        self._tasks.clear()
        self._logger.info("amm_stopped", agent_id=self._agent_id)

    async def handle_quote(self, quote: Quote) -> None:
        """Cancel-replace the desk's two-sided quote for one ETF."""
        await self.cancel_etf_orders(quote.etf, reason="quote refresh")
        if quote.staleness_ms > self._settings.amm.max_quote_staleness_ms:
            self._logger.warning(
                "quote_pulled_for_staleness",
                etf=quote.etf,
                staleness_ms=quote.staleness_ms,
                quote_id=quote.quote_id,
            )
            return
        expires_at = utc_now() + timedelta(milliseconds=quote.validity_ms)
        bid_order = self._make_order(
            quote=quote,
            side=Side.BUY,
            price=quote.bid,
            quantity=quote.bid_size,
            expires_at=expires_at,
        )
        ask_order = self._make_order(
            quote=quote,
            side=Side.SELL,
            price=quote.ask,
            quantity=quote.ask_size,
            expires_at=expires_at,
        )
        await self._publish_order(bid_order, quote.etf, Side.BUY, quote.quote_id, expires_at)
        await self._publish_order(ask_order, quote.etf, Side.SELL, quote.quote_id, expires_at)

    async def handle_event(self, event: OrderEvent) -> None:
        """Track accepted, filled, and cancelled venue states for desk orders."""
        pending = self._pending.get(event.client_order_id)
        if pending is None:
            return
        etf, side, quote_id, expires_at = pending
        if event.state is OrderState.ACCEPTED:
            self._live_orders.setdefault(etf, {})[side] = LiveDeskOrder(
                etf=etf,
                side=side,
                client_order_id=event.client_order_id,
                venue_order_id=event.venue_order_id,
                quote_id=quote_id,
                expires_at=expires_at,
            )
            return
        if event.state in {OrderState.CANCELLED, OrderState.FILLED, OrderState.REJECTED}:
            self._live_orders.get(etf, {}).pop(side, None)
            self._pending.pop(event.client_order_id, None)

    async def cancel_etf_orders(self, etf: str, *, reason: str) -> None:
        """Cancel every live desk order for one ETF; modify is cancel plus new order."""
        for live_order in tuple(self._live_orders.get(etf, {}).values()):
            cancel = CancelOrder(
                client_order_id=f"CXL-{live_order.client_order_id}",
                venue_order_id=live_order.venue_order_id,
                etf=etf,
                agent_id=self._agent_id,
                correlation_id=f"cid-cancel-{live_order.client_order_id}",
                latency=(stamp_emitted(f"amm.cancel.{reason}", at=utc_now()),),
            )
            await self._bus.publish(VENUE_CANCELS, cancel)

    async def _publish_order(
        self,
        order: Order,
        etf: str,
        side: Side,
        quote_id: str,
        expires_at: datetime,
    ) -> None:
        self._pending[order.client_order_id] = (etf, side, quote_id, expires_at)
        await self._bus.publish(VENUE_ORDERS, order)

    def _make_order(
        self,
        *,
        quote: Quote,
        side: Side,
        price: float,
        quantity: int,
        expires_at: datetime,
    ) -> Order:
        self._sequence += 1
        client_order_id = f"AMM-{quote.etf}-{self._sequence:08d}"
        return Order(
            client_order_id=client_order_id,
            etf=quote.etf,
            side=side,
            price=price,
            quantity=quantity,
            order_type=OrderType.LIMIT,
            tif=TimeInForce.DAY,
            agent_id=self._agent_id,
            is_desk=True,
            quote_id=quote.quote_id,
            ts=quote.ts,
            correlation_id=quote.correlation_id,
            latency=(stamp_emitted("amm.quote_order", at=quote.ts),),
        )

    async def _consume_quotes(self) -> None:
        async for quote in self._bus.subscribe(PRICING_QUOTES, Quote):
            await self.handle_quote(quote)

    async def _consume_events(self) -> None:
        async for event in self._bus.subscribe(VENUE_EVENTS, OrderEvent):
            await self.handle_event(event)

    async def _stale_quote_puller(self) -> None:
        interval = self._settings.amm.stale_check_interval_ms / 1_000.0
        while True:
            await asyncio.sleep(interval)
            now = utc_now()
            for etf, side_orders in tuple(self._live_orders.items()):
                if any(live_order.expires_at <= now for live_order in side_orders.values()):
                    await self.cancel_etf_orders(etf, reason="stale quote")
