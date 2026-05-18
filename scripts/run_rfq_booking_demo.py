"""Run the M4 RFQ Gateway + Booking demo."""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from datetime import timedelta
from pathlib import Path

from miniedge.booking import BookingService, BookingStore
from miniedge.bus import InProcessBus
from miniedge.bus.topics import BOOKING_RESULTS, RFQ_OUTCOMES, TRADES
from miniedge.marketdata import SyntheticMarketModel
from miniedge.pricing import PricingEngine
from miniedge.refdata import ReferenceData, load_clients, load_instruments, load_settings
from miniedge.rfq import RFQGateway
from miniedge.schemas import (
    BookingResult,
    BookingStatus,
    InstrumentKind,
    MarketTick,
    RFQAction,
    RFQDecision,
    RFQOutcome,
    RFQRequest,
    RFQStatus,
    Side,
    Trade,
    TradeChannel,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


async def run_demo(seed: int) -> tuple[list[RFQOutcome], list[BookingResult]]:
    """Run scripted RFQs and validation failures through the M4 services."""
    instruments = load_instruments(PROJECT_ROOT / "config" / "instruments.yaml")
    clients = load_clients(PROJECT_ROOT / "config" / "clients.yaml")
    settings = load_settings(PROJECT_ROOT / "config" / "settings.yaml")
    refdata = ReferenceData(instruments, clients)
    bus = InProcessBus()
    pricing = PricingEngine(None, instruments, settings, seed=seed)
    model = SyntheticMarketModel(instruments, settings, seed=seed, start_ts=demo_start())
    batch = model.next_batch()
    for fx_rate in batch.fx_rates:
        pricing.process_fx(fx_rate)
    for tick in batch.constituent_ticks:
        pricing.process_market_tick(tick)
    db_path = PROJECT_ROOT / "data" / "rfq_demo.sqlite"
    if db_path.exists():
        db_path.unlink()
    store = BookingStore(str(db_path))
    booking = BookingService(bus, refdata, settings, store)
    gateway = RFQGateway(bus, pricing, refdata, settings)
    outcomes: list[RFQOutcome] = []
    booking_results: list[BookingResult] = []

    async def monitor_outcomes() -> None:
        async for outcome in bus.subscribe(RFQ_OUTCOMES, RFQOutcome):
            outcomes.append(outcome)

    async def monitor_bookings() -> None:
        async for result in bus.subscribe(BOOKING_RESULTS, BookingResult):
            booking_results.append(result)

    outcome_task = asyncio.create_task(monitor_outcomes())
    booking_task = asyncio.create_task(monitor_bookings())
    await booking.start()
    await gateway.start()
    await asyncio.sleep(0)

    try:
        accepted = await gateway.request_quote(_rfq("RFQ-ACCEPT", "CITADEL_AM"))
        await gateway.decide(
            accepted.rfq_id,
            RFQDecision(
                rfq_id=accepted.rfq_id,
                action=RFQAction.ACCEPT,
                decision_ts=accepted.quoted_at + timedelta(milliseconds=10),
                correlation_id=accepted.correlation_id,
            ),
        )

        expired = await gateway.request_quote(_rfq("RFQ-EXPIRED", "BLACKWOOD"))
        await gateway.decide(
            expired.rfq_id,
            RFQDecision(
                rfq_id=expired.rfq_id,
                action=RFQAction.ACCEPT,
                decision_ts=expired.valid_until_ts + timedelta(milliseconds=1),
                correlation_id=expired.correlation_id,
            ),
        )

        rejected = await gateway.request_quote(_rfq("RFQ-CLIENT-REJECT", "ALPHA_PENSION"))
        await gateway.decide(
            rejected.rfq_id,
            RFQDecision(
                rfq_id=rejected.rfq_id,
                action=RFQAction.REJECT,
                decision_ts=rejected.quoted_at + timedelta(milliseconds=10),
                correlation_id=rejected.correlation_id,
            ),
        )

        lastlook = await gateway.request_quote(_rfq("RFQ-LASTLOOK", "NORTHSTAR"))
        _force_fair_value_move(pricing, instruments)
        await gateway.decide(
            lastlook.rfq_id,
            RFQDecision(
                rfq_id=lastlook.rfq_id,
                action=RFQAction.ACCEPT,
                decision_ts=lastlook.quoted_at + timedelta(milliseconds=20),
                correlation_id=lastlook.correlation_id,
            ),
        )

        credit = await gateway.request_quote(_rfq("RFQ-CREDIT", "ORCHARD", quantity=500_000))
        print(f"RFQ {credit.rfq_id} request_status={credit.status.value} reason={credit.reject_reason}")

        for bad_trade in _bad_trades():
            await bus.publish(TRADES, bad_trade)
        await asyncio.sleep(0.05)
    finally:
        await gateway.stop()
        await booking.stop()
        outcome_task.cancel()
        booking_task.cancel()
        for task in (outcome_task, booking_task):
            try:
                await task
            except asyncio.CancelledError:
                pass
        await bus.close()

    _print_summary(outcomes, booking_results, store)
    return outcomes, booking_results


def _rfq(rfq_id: str, client_id: str, *, quantity: int = 10_000) -> RFQRequest:
    return RFQRequest(
        rfq_id=rfq_id,
        client_id=client_id,
        etf="MEGA",
        side=Side.BUY,
        quantity=quantity,
        received_ts=demo_start(),
        correlation_id=f"cid-{rfq_id}",
    )


def _bad_trades() -> tuple[Trade, ...]:
    return (
        _trade("BAD-INST", etf="NOPE"),
        _trade("BAD-QTY", quantity=0),
        _trade("BAD-CLIP", quantity=10_000_000),
        _trade("BAD-PRICE", price=100.0, fair_value=65.63),
        _trade("DUPLICATE"),
        _trade("DUPLICATE"),
        _trade("BAD-CCY", currency="EUR"),
        _trade("BAD-CP", counterparty="UNKNOWN"),
    )


def _trade(
    trade_id: str,
    *,
    etf: str = "MEGA",
    quantity: int = 10_000,
    price: float = 65.64,
    currency: str = "USD",
    fair_value: float = 65.63,
    counterparty: str = "CITADEL_AM",
) -> Trade:
    return Trade(
        trade_id=trade_id,
        etf=etf,
        side=Side.SELL,
        quantity=quantity,
        price=price,
        currency=currency,
        channel=TradeChannel.RFQ,
        venue="RFQ",
        counterparty_agent_id=counterparty,
        fair_value_at_trade=fair_value,
        quote_id=f"Q-{trade_id}",
        ts=demo_start(),
        correlation_id=f"cid-{trade_id}",
    )


def _force_fair_value_move(pricing: PricingEngine, instruments) -> None:
    mega = next(item for item in instruments.instruments if item.symbol == "MEGA")
    leg = mega.basket[0]
    pricing.process_market_tick(
        MarketTick(
            ticker=leg.ticker,
            instrument_kind=InstrumentKind.CONSTITUENT,
            bid=leg.initial_price * 1.2,
            ask=leg.initial_price * 1.2,
            currency=leg.currency,
            ts=demo_start() + timedelta(milliseconds=1),
            market_factor=0.2,
            correlation_id="cid-demo-lastlook-move",
        )
    )


def _print_summary(
    outcomes: list[RFQOutcome],
    booking_results: list[BookingResult],
    store: BookingStore,
) -> None:
    print("MiniEdge M4 RFQ + Booking demo")
    rfq_counts = Counter(outcome.final_status.value for outcome in outcomes)
    booking_counts = Counter(result.status.value for result in booking_results)
    print(f"rfq_outcomes={dict(sorted(rfq_counts.items()))}")
    print(f"booking_results={dict(sorted(booking_counts.items()))}")
    print("RFQ Pipeline:")
    for outcome in sorted(outcomes, key=lambda item: item.rfq_id):
        print(
            f"  {outcome.rfq_id:<18} {outcome.final_status.value:<16} "
            f"trade={outcome.trade_id or '-'} corr={outcome.correlation_id}"
        )
    print("Booking Results:")
    for result in sorted(booking_results, key=lambda item: item.trade_id):
        status = result.status.value
        failed = result.failed_check or "-"
        reason = result.reason or "-"
        print(f"  {result.trade_id:<18} {status:<8} failed={failed:<30} reason={reason}")
    print(
        "store_counts="
        f"trades:{store.table_count('trades')} "
        f"exceptions:{store.table_count('booking_exceptions')} "
        f"hedges:{store.table_count('hedge_instructions')}"
    )


def demo_start():
    """Return the deterministic demo timestamp."""
    from datetime import UTC, datetime

    return datetime(2026, 1, 2, 8, 0, tzinfo=UTC)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the MiniEdge M4 RFQ + Booking demo.")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    asyncio.run(run_demo(seed=args.seed))


if __name__ == "__main__":
    main()
