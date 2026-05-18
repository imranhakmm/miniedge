"""Run the M3 AMM venue demo on the in-process bus."""

from __future__ import annotations

import argparse
import asyncio
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from miniedge.amm import AMMQuotingService, SyntheticFlowGenerator, VenueSimulator
from miniedge.bus import InProcessBus
from miniedge.bus.topics import (
    MARKET_ETF_TAPE,
    MARKET_FX,
    MARKET_TICKS,
    TRADES,
    VENUE_BOOK,
    VENUE_ORDERS,
)
from miniedge.marketdata import SyntheticMarketModel
from miniedge.pricing import PricingEngine
from miniedge.refdata import load_instruments, load_settings
from miniedge.schemas import BookSnapshot, Trade

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@dataclass
class EdgeTally:
    """Running immediate edge capture against fair value at fill."""

    quantity: int = 0
    signed_edge: float = 0.0

    def add(self, trade: Trade) -> None:
        """Accumulate signed desk edge in price units times shares."""
        if trade.side.value == "SELL":
            edge = trade.price - trade.fair_value_at_trade
        else:
            edge = trade.fair_value_at_trade - trade.price
        self.quantity += trade.quantity
        self.signed_edge += edge * trade.quantity

    @property
    def avg_edge(self) -> float:
        """Average immediate edge per share."""
        if self.quantity == 0:
            return 0.0
        return self.signed_edge / self.quantity


async def run_demo(seed: int, steps: int, speed: float) -> tuple[list[Trade], dict[str, EdgeTally]]:
    """Run market data, pricing, AMM, venue, and flow agents."""
    instruments = load_instruments(PROJECT_ROOT / "config" / "instruments.yaml")
    settings = load_settings(PROJECT_ROOT / "config" / "settings.yaml")
    bus = InProcessBus()
    pricing = PricingEngine(bus, instruments, settings, seed=seed)
    venue = VenueSimulator(bus, instruments, settings)
    amm = AMMQuotingService(bus, settings)
    flow = SyntheticFlowGenerator(settings, seed=seed)
    model = SyntheticMarketModel(
        instruments,
        settings,
        seed=seed,
        start_ts=pricing_demo_start(),
    )
    batches = [model.next_batch() for _ in range(steps + settings.amm.informed_lookahead_steps + 1)]
    market_factors = tuple(batch.market_factor for batch in batches)
    trades: list[Trade] = []
    latest_books: dict[str, BookSnapshot] = {}
    edge_by_etf: dict[str, EdgeTally] = defaultdict(EdgeTally)

    async def monitor_trades() -> None:
        async for trade in bus.subscribe(TRADES, Trade):
            trades.append(trade)
            edge_by_etf[trade.etf].add(trade)
            print(
                "TRADE "
                f"{trade.etf} desk={trade.side.value} qty={trade.quantity} "
                f"px={trade.price:.4f} aggr={trade.aggressor_side.value if trade.aggressor_side else '?'} "
                f"fv={trade.fair_value_at_trade:.4f} cp={trade.counterparty_agent_id}"
            )

    async def monitor_books() -> None:
        async for snapshot in bus.subscribe(VENUE_BOOK, BookSnapshot):
            latest_books[snapshot.etf] = snapshot

    trade_task = asyncio.create_task(monitor_trades())
    book_task = asyncio.create_task(monitor_books())
    await pricing.start()
    await venue.start()
    await amm.start()
    await asyncio.sleep(0)

    try:
        for step, batch in enumerate(batches[:steps]):
            for fx_rate in batch.fx_rates:
                await bus.publish(MARKET_FX, fx_rate)
            for tick in batch.constituent_ticks:
                await bus.publish(MARKET_TICKS, tick)
            for tick in batch.etf_ticks:
                await bus.publish(MARKET_ETF_TAPE, tick)
            await asyncio.sleep(max(0.001, 1.0 / (settings.market_data.tick_rate_hz * speed)))
            for decision in flow.generate(
                step=step,
                quotes=pricing.latest_quotes,
                market_factors=market_factors,
                ts=batch.ts,
            ):
                await bus.publish(VENUE_ORDERS, decision.order)
            await asyncio.sleep(max(0.003, settings.amm.venue_latency_ms / 500.0))
    finally:
        await amm.stop()
        await venue.stop()
        await pricing.stop()
        trade_task.cancel()
        book_task.cancel()
        for task in (trade_task, book_task):
            try:
                await task
            except asyncio.CancelledError:
                pass
        await bus.close()

    print("MiniEdge M3 AMM demo")
    print(f"seed={seed} steps={steps} speed={speed}")
    print("ETF   BestBid   BestAsk  BidQty  AskQty  DeskQty  AvgEdge")
    for etf in sorted(latest_books):
        snapshot = latest_books[etf]
        bid = snapshot.bids[0] if snapshot.bids else None
        ask = snapshot.asks[0] if snapshot.asks else None
        tally = edge_by_etf[etf]
        print(
            f"{etf:<5} "
            f"{bid.price if bid else 0.0:8.4f} {ask.price if ask else 0.0:8.4f} "
            f"{bid.quantity if bid else 0:6d} {ask.quantity if ask else 0:6d} "
            f"{tally.quantity:7d} {tally.avg_edge:8.5f}"
        )
    return trades, edge_by_etf


def pricing_demo_start():
    """Keep the simulated clock deterministic and aligned with M2."""
    from datetime import UTC, datetime

    return datetime(2026, 1, 2, 8, 0, tzinfo=UTC)


def main() -> None:
    """Parse CLI flags and run the async AMM demo."""
    parser = argparse.ArgumentParser(description="Run the MiniEdge M3 AMM demo.")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--steps", type=int, default=20)
    parser.add_argument("--speed", type=float, default=500.0)
    args = parser.parse_args()
    asyncio.run(run_demo(seed=args.seed, steps=args.steps, speed=args.speed))


if __name__ == "__main__":
    main()
