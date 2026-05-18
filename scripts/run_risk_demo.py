"""Run the M5 full-pipeline risk and inventory-skew demo."""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from miniedge.amm import AMMQuotingService, VenueSimulator
from miniedge.booking import BookingService, BookingStore
from miniedge.bus import InProcessBus
from miniedge.bus.topics import (
    BOOKING_RESULTS,
    MARKET_ETF_TAPE,
    MARKET_FX,
    MARKET_TICKS,
    PRICING_QUOTES,
    RISK_DESK,
    RISK_INVENTORY,
    RISK_PNL,
    RISK_POSITIONS,
    TRADES,
    VENUE_ORDERS,
)
from miniedge.clientsim import ClientSimulator
from miniedge.marketdata import SyntheticMarketModel
from miniedge.pricing import PricingEngine
from miniedge.refdata import ReferenceData, load_clients, load_instruments, load_settings
from miniedge.rfq import RFQGateway
from miniedge.risk import RiskService
from miniedge.schemas import (
    BookingResult,
    DeskRiskSnapshot,
    InventoryState,
    Order,
    OrderType,
    PnLBreakdown,
    Position,
    Quote,
    Side,
    TimeInForce,
    Trade,
    TradeChannel,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@dataclass
class DemoState:
    """Latest bus state captured for a readable terminal report."""

    quotes: dict[str, Quote]
    positions: dict[str, Position]
    inventories: dict[str, InventoryState]
    pnl: dict[str, PnLBreakdown]
    desk: DeskRiskSnapshot | None
    bookings: list[BookingResult]
    trades: list[Trade]


async def run_demo(seed: int, steps: int, speed: float) -> DemoState:
    """Run market data, pricing, execution, RFQ, booking, risk, and clients."""
    instruments = load_instruments(PROJECT_ROOT / "config" / "instruments.yaml")
    clients = load_clients(PROJECT_ROOT / "config" / "clients.yaml")
    settings = load_settings(PROJECT_ROOT / "config" / "settings.yaml")
    refdata = ReferenceData(instruments, clients)
    bus = InProcessBus()
    pricing = PricingEngine(bus, instruments, settings, seed=seed)
    venue = VenueSimulator(bus, instruments, settings)
    amm = AMMQuotingService(bus, settings)
    db_path = PROJECT_ROOT / "data" / "risk_demo.sqlite"
    if db_path.exists():
        db_path.unlink()
    booking = BookingService(bus, refdata, settings, BookingStore(str(db_path)))
    risk = RiskService(bus, refdata, settings, seed=seed)
    gateway = RFQGateway(bus, pricing, refdata, settings)
    clientsim = ClientSimulator(refdata, settings, seed=seed)
    model = SyntheticMarketModel(
        instruments,
        settings,
        seed=seed,
        start_ts=demo_start(),
    )
    batches = [model.next_batch() for _ in range(steps + settings.amm.informed_lookahead_steps + 1)]
    market_factors = tuple(batch.market_factor for batch in batches)
    state = DemoState(
        quotes={},
        positions={},
        inventories={},
        pnl={},
        desk=None,
        bookings=[],
        trades=[],
    )

    monitor_tasks = _start_monitors(bus, state)
    await pricing.start()
    await venue.start()
    await amm.start()
    await booking.start()
    await risk.start()
    await gateway.start()
    await asyncio.sleep(0)

    before_quote: Quote | None = None
    after_quote: Quote | None = None
    try:
        first_batch = batches[0]
        await _publish_market_batch(bus, first_batch)
        await asyncio.sleep(0.05)
        before_quote = await _wait_for_quote(pricing, "MEGA")

        await _inject_inventory_build_trade(bus, before_quote, refdata)
        after_quote = await _wait_for_quote(
            pricing,
            "MEGA",
            min_inventory_skew=0.000001,
        )
        await asyncio.sleep(0.05)
        await _inject_aggressive_venue_order(bus, after_quote)

        for step, batch in enumerate(batches[1:steps]):
            await _publish_market_batch(bus, batch)
            await clientsim.run_rfq_step(gateway, ts=batch.ts)
            for decision in clientsim.generate_venue_flow(
                step=step,
                quotes=pricing.latest_quotes,
                market_factors=market_factors,
                ts=batch.ts,
            ):
                await bus.publish(VENUE_ORDERS, decision.order)
            await asyncio.sleep(max(0.001, 1.0 / (settings.market_data.tick_rate_hz * speed)))
    finally:
        await gateway.stop()
        await risk.stop()
        await booking.stop()
        await amm.stop()
        await venue.stop()
        await pricing.stop()
        for task in monitor_tasks:
            task.cancel()
        for task in monitor_tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
        await bus.close()

    _print_summary(seed, steps, speed, state, before_quote, after_quote)
    return state


def _start_monitors(bus: InProcessBus, state: DemoState) -> tuple[asyncio.Task[None], ...]:
    async def quotes() -> None:
        async for quote in bus.subscribe(PRICING_QUOTES, Quote):
            state.quotes[quote.etf] = quote

    async def positions() -> None:
        async for position in bus.subscribe(RISK_POSITIONS, Position):
            state.positions[position.etf] = position

    async def inventories() -> None:
        async for inventory in bus.subscribe(RISK_INVENTORY, InventoryState):
            state.inventories[inventory.etf] = inventory

    async def pnl() -> None:
        async for breakdown in bus.subscribe(RISK_PNL, PnLBreakdown):
            state.pnl[breakdown.etf] = breakdown

    async def desk() -> None:
        async for snapshot in bus.subscribe(RISK_DESK, DeskRiskSnapshot):
            state.desk = snapshot

    async def bookings() -> None:
        async for result in bus.subscribe(BOOKING_RESULTS, BookingResult):
            state.bookings.append(result)

    async def trades() -> None:
        async for trade in bus.subscribe(TRADES, Trade):
            state.trades.append(trade)

    return (
        asyncio.create_task(quotes()),
        asyncio.create_task(positions()),
        asyncio.create_task(inventories()),
        asyncio.create_task(pnl()),
        asyncio.create_task(desk()),
        asyncio.create_task(bookings()),
        asyncio.create_task(trades()),
    )


async def _publish_market_batch(bus: InProcessBus, batch) -> None:
    for fx_rate in batch.fx_rates:
        await bus.publish(MARKET_FX, fx_rate)
    for tick in batch.constituent_ticks:
        await bus.publish(MARKET_TICKS, tick)
    for tick in batch.etf_ticks:
        await bus.publish(MARKET_ETF_TAPE, tick)


async def _wait_for_quote(
    pricing: PricingEngine,
    etf: str,
    *,
    min_inventory_skew: float = 0.0,
) -> Quote:
    for _ in range(100):
        quote = pricing.latest_quotes.get(etf)
        if quote is not None and abs(quote.inventory_skew) >= min_inventory_skew:
            return quote
        await asyncio.sleep(0.01)
    raise RuntimeError(f"timed out waiting for quote: {etf}")


async def _inject_inventory_build_trade(
    bus: InProcessBus,
    quote: Quote,
    refdata: ReferenceData,
) -> None:
    instrument = refdata.get_instrument(quote.etf)
    trade = Trade(
        trade_id="RISK-DEMO-LONG-0001",
        etf=quote.etf,
        side=Side.BUY,
        quantity=instrument.inventory_limit // 2,
        price=quote.fair_value,
        currency=instrument.listing_currency,
        channel=TradeChannel.RFQ,
        venue="RFQ",
        counterparty_agent_id="CITADEL_AM",
        quote_id=quote.quote_id,
        fair_value_at_trade=quote.fair_value,
        ts=quote.ts,
        correlation_id="cid-risk-demo-long",
    )
    await bus.publish(TRADES, trade)
    await asyncio.sleep(0.05)


async def _inject_aggressive_venue_order(bus: InProcessBus, quote: Quote) -> None:
    order = Order(
        client_order_id="CLIENTSIM-MKT-BUY-0001",
        etf=quote.etf,
        side=Side.BUY,
        price=None,
        quantity=min(1_000, quote.ask_size),
        order_type=OrderType.MARKET,
        tif=TimeInForce.IOC,
        agent_id="CLIENTSIM_NOISE",
        is_desk=False,
        ts=quote.ts,
        correlation_id="cid-risk-demo-venue-flow",
    )
    await bus.publish(VENUE_ORDERS, order)
    await asyncio.sleep(0.05)


def _print_summary(
    seed: int,
    steps: int,
    speed: float,
    state: DemoState,
    before_quote: Quote | None,
    after_quote: Quote | None,
) -> None:
    print("MiniEdge M5 Risk + Feedback Loop demo")
    print(f"seed={seed} steps={steps} speed={speed}")
    if before_quote is not None and after_quote is not None:
        print("MEGA quote before/after forced inventory build:")
        print(
            f"  before bid={before_quote.bid:.4f} ask={before_quote.ask:.4f} "
            f"fv={before_quote.fair_value:.4f} skew={before_quote.inventory_skew:.6f}"
        )
        print(
            f"  after  bid={after_quote.bid:.4f} ask={after_quote.ask:.4f} "
            f"fv={after_quote.fair_value:.4f} skew={after_quote.inventory_skew:.6f}"
        )
    print("Positions & Inventory:")
    for etf in sorted(state.positions):
        position = state.positions[etf]
        inventory = state.inventories.get(etf)
        breakdown = state.pnl.get(etf)
        print(
            f"  {etf:<5} net={position.net_qty:8d} "
            f"util={inventory.utilisation if inventory else 0.0:7.2%} "
            f"real={position.realised_pnl:10.2f} unrl={position.unrealised_pnl:10.2f} "
            f"spread={breakdown.spread_pnl if breakdown else 0.0:10.2f} "
            f"adv={breakdown.adverse_selection_pnl if breakdown else 0.0:10.2f} "
            f"inv={breakdown.inventory_pnl if breakdown else 0.0:10.2f}"
        )
    if state.desk is not None:
        print(
            "DeskRisk "
            f"real={state.desk.total_realised_pnl:.2f} "
            f"unrl={state.desk.total_unrealised_pnl:.2f} "
            f"gross={state.desk.gross_exposure:.2f} "
            f"net={state.desk.net_exposure:.2f} "
            f"worst={state.desk.worst_etf or '-'} "
            f"basket_risk={state.desk.basket_risk:.2f}"
        )
    booking_counts = Counter(result.status.value for result in state.bookings)
    channel_counts = Counter(trade.channel.value for trade in state.trades)
    print(f"booking_results={dict(sorted(booking_counts.items()))}")
    print(f"trades_by_channel={dict(sorted(channel_counts.items()))}")


def demo_start():
    """Return the deterministic demo timestamp."""
    from datetime import UTC, datetime

    return datetime(2026, 1, 2, 8, 0, tzinfo=UTC)


def main() -> None:
    """Parse CLI flags and run the async risk demo."""
    parser = argparse.ArgumentParser(description="Run the MiniEdge M5 risk demo.")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--steps", type=int, default=24)
    parser.add_argument("--speed", type=float, default=500.0)
    args = parser.parse_args()
    asyncio.run(run_demo(seed=args.seed, steps=args.steps, speed=args.speed))


if __name__ == "__main__":
    main()
