"""AMM service, venue, flow, and adverse-selection tests."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import BaseModel

from miniedge.amm import AMMQuotingService, SyntheticFlowGenerator, VenueSimulator
from miniedge.bus import AbstractBus
from miniedge.bus.topics import VENUE_CANCELS, VENUE_ORDERS
from miniedge.schemas import (
    BookSnapshot,
    CancelOrder,
    Order,
    OrderEvent,
    OrderState,
    OrderType,
    Quote,
    Settings,
    Side,
    SpreadBreakdown,
    TimeInForce,
    Trade,
)

TS = datetime(2026, 1, 2, 8, 0, tzinfo=UTC)


class RecordingBus(AbstractBus):
    """Small bus test double that records publications."""

    def __init__(self) -> None:
        self.published: list[tuple[str, BaseModel]] = []

    async def publish(self, topic: str, message: BaseModel) -> None:
        self.published.append((topic, message))

    def subscribe(self, topic: str, model: type):
        async def empty() -> AsyncIterator:
            while True:
                await asyncio.sleep(60)
                if False:
                    yield model

        return empty()

    async def close(self) -> None:
        return None


def make_quote(
    etf: str = "MEGA",
    *,
    bid: float = 99.95,
    ask: float = 100.05,
    fair_value: float = 100.0,
    validity_ms: int = 500,
    quote_id: str = "Q1",
) -> Quote:
    """Create a fully populated quote for AMM tests."""
    spread = SpreadBreakdown(
        etf=etf,
        base_spread_bps=1.0,
        volatility_multiplier=1.0,
        size_factor=0.0,
        half_spread=0.05,
        inventory_skew=0.0,
    )
    return Quote(
        quote_id=quote_id,
        etf=etf,
        bid=bid,
        ask=ask,
        bid_size=100_000,
        ask_size=100_000,
        fair_value=fair_value,
        inav=fair_value,
        premium_discount=0.0,
        staleness_ms=0,
        half_spread=0.05,
        base_spread_component=0.05,
        vol_component=0.0,
        size_component=0.0,
        inventory_skew=0.0,
        spread=spread,
        valid_until=TS + timedelta(milliseconds=validity_ms),
        validity_ms=validity_ms,
        ts=TS,
        correlation_id=f"cid-{quote_id}",
    )


def venue_order(
    venue_order_id: str,
    side: Side,
    quantity: int,
    *,
    price: float | None = None,
    order_type: OrderType = OrderType.LIMIT,
    tif: TimeInForce = TimeInForce.DAY,
    is_desk: bool = False,
    agent_id: str = "A",
    quote_id: str | None = None,
) -> Order:
    """Create a venue-ready order."""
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
        quote_id=quote_id,
        ts=TS,
        correlation_id=f"cid-{venue_order_id}",
    )


def test_market_buy_crossing_desk_ask_produces_amm_trade(project_root, settings: Settings) -> None:
    """When a client lifts the desk ask, the resulting trade has desk side SELL."""
    from miniedge.refdata import load_instruments

    universe = load_instruments(project_root / "config" / "instruments.yaml")
    venue = VenueSimulator(None, universe, settings)
    venue.update_quote_fair_value(make_quote())
    venue.submit_order(
        venue_order(
            "ASK1",
            Side.SELL,
            10_000,
            price=100.05,
            is_desk=True,
            agent_id="AMM_DESK",
            quote_id="Q1",
        )
    )

    result = venue.submit_order(
        venue_order("BUY1", Side.BUY, 1_000, order_type=OrderType.MARKET, tif=TimeInForce.IOC, agent_id="NOISE")
    )

    assert len(result.trades) == 1
    trade = result.trades[0]
    assert trade.side is Side.SELL
    assert trade.aggressor_side is Side.BUY
    assert trade.channel.value == "AMM"
    assert trade.counterparty_agent_id == "NOISE"


@pytest.mark.asyncio
async def test_amm_cancel_replace_publishes_cancels_before_new_orders(settings: Settings) -> None:
    """A refreshed quote cancels old desk orders before new ones are posted."""
    bus = RecordingBus()
    service = AMMQuotingService(bus, settings)
    quote1 = make_quote(quote_id="Q1")
    await service.handle_quote(quote1)
    first_orders = [message for topic, message in bus.published if topic == VENUE_ORDERS]
    for index, order in enumerate(first_orders):
        assert isinstance(order, Order)
        await service.handle_event(
            OrderEvent(
                venue_order_id=f"V{index}",
                client_order_id=order.client_order_id,
                etf=order.etf,
                state=OrderState.ACCEPTED,
                leaves_qty=order.quantity,
            )
        )

    bus.published.clear()
    await service.handle_quote(make_quote(bid=99.96, ask=100.06, quote_id="Q2"))

    assert [topic for topic, _ in bus.published[:2]] == [VENUE_CANCELS, VENUE_CANCELS]
    assert [topic for topic, _ in bus.published[2:]] == [VENUE_ORDERS, VENUE_ORDERS]


@pytest.mark.asyncio
async def test_amm_stale_quote_pull_cancels_resting_orders(settings: Settings) -> None:
    """Quote validity expiry triggers stale-quote pulls."""
    amm_settings = settings.amm.model_copy(update={"stale_check_interval_ms": 5})
    local_settings = settings.model_copy(update={"amm": amm_settings})
    bus = RecordingBus()
    service = AMMQuotingService(bus, local_settings)
    quote = make_quote(validity_ms=5, quote_id="STALE")
    await service.start()
    try:
        await service.handle_quote(quote)
        first_orders = [message for topic, message in bus.published if topic == VENUE_ORDERS]
        for index, order in enumerate(first_orders):
            assert isinstance(order, Order)
            await service.handle_event(
                OrderEvent(
                    venue_order_id=f"STALE-V{index}",
                    client_order_id=order.client_order_id,
                    etf=order.etf,
                    state=OrderState.ACCEPTED,
                    leaves_qty=order.quantity,
                )
            )
        bus.published.clear()
        await asyncio.sleep(0.03)
    finally:
        await service.stop()

    cancels = [message for topic, message in bus.published if topic == VENUE_CANCELS]
    assert len(cancels) >= 2
    assert all(isinstance(cancel, CancelOrder) for cancel in cancels)


def test_adverse_selection_edges_are_worse_than_noise(project_root, settings: Settings) -> None:
    """Informed flow lifting stale quotes has worse immediate edge than noise flow."""
    from miniedge.refdata import load_instruments

    universe = load_instruments(project_root / "config" / "instruments.yaml")

    def edge_for(agent_id: str, fair_value: float, side: Side) -> float:
        venue = VenueSimulator(None, universe, settings)
        venue.update_quote_fair_value(make_quote(fair_value=fair_value))
        venue.submit_order(
            venue_order("BID", Side.BUY, 100_000, price=99.95, is_desk=True, agent_id="AMM_DESK")
        )
        venue.submit_order(
            venue_order("ASK", Side.SELL, 100_000, price=100.05, is_desk=True, agent_id="AMM_DESK")
        )
        result = venue.submit_order(
            venue_order(
                f"{agent_id}-MKT",
                side,
                5_000,
                order_type=OrderType.MARKET,
                tif=TimeInForce.IOC,
                agent_id=agent_id,
            )
        )
        trade = result.trades[0]
        return (
            trade.price - trade.fair_value_at_trade
            if trade.side is Side.SELL
            else trade.fair_value_at_trade - trade.price
        )

    noise_edge = edge_for("NOISE", fair_value=100.0, side=Side.BUY)
    informed_edge = edge_for("INFORMED", fair_value=100.20, side=Side.BUY)

    assert informed_edge < noise_edge
    assert informed_edge < 0


def test_flow_and_trades_are_deterministic(project_root, settings: Settings) -> None:
    """Two seeded flow runs produce identical order and trade streams."""
    from miniedge.refdata import load_instruments

    amm_settings = settings.amm.model_copy(
        update={
            "noise_order_probability": 1.0,
            "informed_order_probability": 1.0,
            "informed_move_threshold_bps": 0.0,
            "flow_min_size": 1_000,
            "flow_max_size": 1_000,
        }
    )
    local_settings = settings.model_copy(update={"amm": amm_settings})
    universe = load_instruments(project_root / "config" / "instruments.yaml")
    quote = make_quote()
    factors = (0.0, 0.0001, 0.0003, 0.0005, 0.0007)

    def run_once() -> tuple[tuple[str, str, int, float, str], ...]:
        venue = VenueSimulator(None, universe, local_settings)
        venue.update_quote_fair_value(quote)
        venue.submit_order(
            venue_order("BID", Side.BUY, 1_000_000, price=quote.bid, is_desk=True, quote_id=quote.quote_id)
        )
        venue.submit_order(
            venue_order("ASK", Side.SELL, 1_000_000, price=quote.ask, is_desk=True, quote_id=quote.quote_id)
        )
        flow = SyntheticFlowGenerator(local_settings, seed=42)
        trades: list[Trade] = []
        for step in range(2):
            for decision in flow.generate(
                step=step,
                quotes={"MEGA": quote},
                market_factors=factors,
                ts=TS,
            ):
                trades.extend(venue.submit_order(decision.order).trades)
        return tuple(
            (
                trade.etf,
                trade.side.value,
                trade.quantity,
                trade.price,
                trade.counterparty_agent_id or "",
            )
            for trade in trades
        )

    assert run_once() == run_once()


def test_book_snapshot_contains_best_levels(project_root, settings: Settings) -> None:
    """Venue snapshots expose top-of-book levels for the future blotter."""
    from miniedge.refdata import load_instruments

    universe = load_instruments(project_root / "config" / "instruments.yaml")
    venue = VenueSimulator(None, universe, settings)
    venue.submit_order(venue_order("B1", Side.BUY, 1_000, price=99.90))
    venue.submit_order(venue_order("A1", Side.SELL, 2_000, price=100.10))

    snapshot = venue.book("MEGA").snapshot(depth=5, ts=TS, correlation_id="cid-book")

    assert isinstance(snapshot, BookSnapshot)
    assert snapshot.bids[0].price == 99.90
    assert snapshot.asks[0].price == 100.10
