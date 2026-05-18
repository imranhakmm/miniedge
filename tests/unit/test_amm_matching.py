"""Matching-engine tests for the synthetic venue."""

from datetime import UTC, datetime

from miniedge.amm import LimitOrderBook
from miniedge.schemas import Order, OrderType, Side, TimeInForce

TS = datetime(2026, 1, 2, 8, 0, tzinfo=UTC)


def make_order(
    venue_order_id: str,
    side: Side,
    quantity: int,
    *,
    price: float | None = None,
    order_type: OrderType = OrderType.LIMIT,
    tif: TimeInForce = TimeInForce.DAY,
    is_desk: bool = False,
    agent_id: str = "A",
) -> Order:
    """Create a venue-ready order for matching tests."""
    return Order(
        client_order_id=f"CO-{venue_order_id}",
        venue_order_id=venue_order_id,
        etf="MEGA",
        side=side,
        price=price,
        quantity=quantity,
        order_type=order_type,
        tif=tif,
        agent_id=agent_id,
        is_desk=is_desk,
        ts=TS,
        correlation_id=f"cid-{venue_order_id}",
    )


def test_price_time_priority_and_partial_passive_fill() -> None:
    """Same-price orders fill FIFO and leave residual on the second passive order."""
    book = LimitOrderBook("MEGA")
    book.submit(make_order("S1", Side.SELL, 100, price=101.0))
    book.submit(make_order("S2", Side.SELL, 100, price=101.0))

    result = book.submit(
        make_order("B1", Side.BUY, 150, order_type=OrderType.MARKET, tif=TimeInForce.IOC)
    )
    snapshot = book.snapshot(depth=5, ts=TS, correlation_id="cid-snap")

    assert [(fill.passive_order.venue_order_id, fill.quantity) for fill in result.fills] == [
        ("S1", 100),
        ("S2", 50),
    ]
    assert snapshot.asks[0].quantity == 50


def test_market_order_walks_multiple_price_levels() -> None:
    """A market order walks the opposite book from best price outward."""
    book = LimitOrderBook("MEGA")
    book.submit(make_order("S1", Side.SELL, 100, price=101.0))
    book.submit(make_order("S2", Side.SELL, 100, price=102.0))

    result = book.submit(
        make_order("B1", Side.BUY, 150, order_type=OrderType.MARKET, tif=TimeInForce.IOC)
    )

    assert [(fill.price, fill.quantity) for fill in result.fills] == [(101.0, 100), (102.0, 50)]
    assert result.incoming_leaves_qty == 0


def test_limit_order_rests_when_not_marketable_and_crosses_when_marketable() -> None:
    """Passive limits rest; marketable limits execute at the passive price."""
    book = LimitOrderBook("MEGA")
    rest_result = book.submit(make_order("B1", Side.BUY, 100, price=99.0))
    book.submit(make_order("S1", Side.SELL, 100, price=101.0))

    cross_result = book.submit(make_order("B2", Side.BUY, 75, price=101.5))

    assert rest_result.resting_order is not None
    assert cross_result.fills[0].price == 101.0
    assert cross_result.fills[0].quantity == 75


def test_cancel_removes_resting_order() -> None:
    """Cancel by venue id removes the order from its FIFO level."""
    book = LimitOrderBook("MEGA")
    book.submit(make_order("B1", Side.BUY, 100, price=99.0))

    removed = book.cancel("B1")
    snapshot = book.snapshot(depth=5, ts=TS, correlation_id="cid-snap")

    assert removed is not None
    assert snapshot.bids == ()
    assert book.resting_order_ids() == ()


def test_conservation_each_fill_has_two_opposite_sides() -> None:
    """Every fill has one buyer and one seller for the same matched quantity."""
    book = LimitOrderBook("MEGA")
    book.submit(make_order("S1", Side.SELL, 100, price=101.0))
    book.submit(make_order("S2", Side.SELL, 100, price=102.0))

    result = book.submit(
        make_order("B1", Side.BUY, 150, order_type=OrderType.MARKET, tif=TimeInForce.IOC)
    )
    bought = sum(fill.quantity for fill in result.fills if fill.aggressor_side is Side.BUY)
    sold = sum(fill.quantity for fill in result.fills if fill.passive_order.side is Side.SELL)

    assert bought == sold == 150
    assert all(fill.aggressor_order.side is not fill.passive_order.side for fill in result.fills)
