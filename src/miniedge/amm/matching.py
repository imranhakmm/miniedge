"""Price-time priority limit order book and matching engine."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from miniedge.schemas import BookLevel, BookSnapshot, Order, Side
from miniedge.schemas.enums import OrderType, TimeInForce


@dataclass
class RestingOrder:
    """Mutable resting order state held inside a price-level FIFO queue."""

    order: Order
    remaining_quantity: int
    sequence: int

    @property
    def venue_order_id(self) -> str:
        """Venue id assigned before the order rests in the book."""
        if self.order.venue_order_id is None:
            raise ValueError("resting order has no venue_order_id")
        return self.order.venue_order_id


@dataclass(frozen=True)
class Fill:
    """One matched fill between an aggressor and a passive resting order."""

    etf: str
    price: float
    quantity: int
    aggressor_order: Order
    passive_order: Order
    passive_leaves_qty: int
    aggressor_leaves_qty: int
    ts: datetime

    @property
    def aggressor_side(self) -> Side:
        """Incoming order side that caused this fill."""
        return self.aggressor_order.side


@dataclass(frozen=True)
class MatchResult:
    """Result of applying one order to the book."""

    incoming_order: Order
    accepted: bool
    reason: str | None
    incoming_leaves_qty: int
    resting_order: RestingOrder | None
    fills: tuple[Fill, ...]


class LimitOrderBook:
    """Single-ETF book with strict price-time priority."""

    def __init__(self, etf: str) -> None:
        self._etf = etf
        self._bids: dict[float, deque[RestingOrder]] = {}
        self._asks: dict[float, deque[RestingOrder]] = {}
        self._orders: dict[str, RestingOrder] = {}
        self._sequence = 0

    @property
    def etf(self) -> str:
        """ETF symbol handled by this book."""
        return self._etf

    def submit(self, order: Order) -> MatchResult:
        """Match a new incoming order and rest any eligible residual quantity."""
        if order.venue_order_id is None:
            raise ValueError("venue_order_id must be assigned before matching")
        incoming_remaining = order.quantity
        fills: list[Fill] = []
        while incoming_remaining > 0 and self._is_marketable(order):
            best_level = self._best_opposite_level(order.side)
            if best_level is None:
                break
            passive = best_level[0]
            fill_quantity = min(incoming_remaining, passive.remaining_quantity)
            incoming_remaining -= fill_quantity
            passive.remaining_quantity -= fill_quantity
            fills.append(
                Fill(
                    etf=self._etf,
                    price=_required_price(passive.order),
                    quantity=fill_quantity,
                    aggressor_order=order,
                    passive_order=passive.order,
                    passive_leaves_qty=passive.remaining_quantity,
                    aggressor_leaves_qty=incoming_remaining,
                    ts=order.ts,
                )
            )
            if passive.remaining_quantity == 0:
                best_level.popleft()
                self._orders.pop(passive.venue_order_id, None)
                self._remove_empty_level(passive.order.side, _required_price(passive.order))

        resting_order: RestingOrder | None = None
        if (
            incoming_remaining > 0
            and order.order_type is OrderType.LIMIT
            and order.tif is TimeInForce.DAY
        ):
            resting_order = self._rest(order, incoming_remaining)
            incoming_remaining = 0
        return MatchResult(
            incoming_order=order,
            accepted=True,
            reason=None,
            incoming_leaves_qty=incoming_remaining,
            resting_order=resting_order,
            fills=tuple(fills),
        )

    def cancel(self, venue_order_id: str) -> RestingOrder | None:
        """Remove a resting order by venue id, preserving cancel/new priority semantics."""
        resting = self._orders.pop(venue_order_id, None)
        if resting is None:
            return None
        price = _required_price(resting.order)
        levels = self._levels_for_side(resting.order.side)
        queue = levels.get(price)
        if queue is None:
            return resting
        levels[price] = deque(order for order in queue if order.venue_order_id != venue_order_id)
        self._remove_empty_level(resting.order.side, price)
        return resting

    def snapshot(self, depth: int, ts: datetime, correlation_id: str) -> BookSnapshot:
        """Return the top `depth` price levels on both sides, best first."""
        return BookSnapshot(
            etf=self._etf,
            bids=tuple(_levels_to_book_levels(self._bids, reverse=True, depth=depth)),
            asks=tuple(_levels_to_book_levels(self._asks, reverse=False, depth=depth)),
            ts=ts,
            correlation_id=correlation_id,
        )

    def resting_order_ids(self) -> tuple[str, ...]:
        """Return resting venue order ids for tests and service bookkeeping."""
        return tuple(sorted(self._orders))

    def _rest(self, order: Order, quantity: int) -> RestingOrder:
        self._sequence += 1
        resting = RestingOrder(order=order, remaining_quantity=quantity, sequence=self._sequence)
        price = _required_price(order)
        self._levels_for_side(order.side).setdefault(price, deque()).append(resting)
        self._orders[resting.venue_order_id] = resting
        return resting

    def _is_marketable(self, order: Order) -> bool:
        best_price = self._best_opposite_price(order.side)
        if best_price is None:
            return False
        if order.order_type is OrderType.MARKET:
            return True
        order_price = _required_price(order)
        if order.side is Side.BUY:
            return order_price >= best_price
        return order_price <= best_price

    def _best_opposite_price(self, side: Side) -> float | None:
        opposite = self._asks if side is Side.BUY else self._bids
        if not opposite:
            return None
        return min(opposite) if side is Side.BUY else max(opposite)

    def _best_opposite_level(self, side: Side) -> deque[RestingOrder] | None:
        price = self._best_opposite_price(side)
        if price is None:
            return None
        return (self._asks if side is Side.BUY else self._bids)[price]

    def _levels_for_side(self, side: Side) -> dict[float, deque[RestingOrder]]:
        return self._bids if side is Side.BUY else self._asks

    def _remove_empty_level(self, side: Side, price: float) -> None:
        levels = self._levels_for_side(side)
        queue = levels.get(price)
        if queue is not None and not queue:
            levels.pop(price, None)


def _required_price(order: Order) -> float:
    if order.price is None:
        raise ValueError("resting/passive orders must have a price")
    return order.price


def _levels_to_book_levels(
    levels: dict[float, deque[RestingOrder]], *, reverse: bool, depth: int
) -> Iterable[BookLevel]:
    for price in sorted(levels, reverse=reverse)[:depth]:
        queue = levels[price]
        yield BookLevel(
            price=price,
            quantity=sum(order.remaining_quantity for order in queue),
            order_count=len(queue),
        )
