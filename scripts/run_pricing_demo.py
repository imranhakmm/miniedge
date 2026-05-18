"""Run the M2 market-data and pricing demo on the in-process bus."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from miniedge.bus import InProcessBus
from miniedge.marketdata import MarketDataService
from miniedge.pricing import PricingEngine
from miniedge.refdata import load_clients, load_instruments, load_settings
from miniedge.schemas import CreationRedemptionAction

PROJECT_ROOT = Path(__file__).resolve().parents[1]


async def run_demo(seed: int, steps: int, speed: float) -> None:
    """Boot market data and pricing, then print a compact quote board."""
    instruments = load_instruments(PROJECT_ROOT / "config" / "instruments.yaml")
    _clients = load_clients(PROJECT_ROOT / "config" / "clients.yaml")
    settings = load_settings(PROJECT_ROOT / "config" / "settings.yaml")
    bus = InProcessBus()
    market_data = MarketDataService(bus, instruments, settings, seed=seed)
    pricing = PricingEngine(bus, instruments, settings, seed=seed)
    await pricing.start()
    await asyncio.sleep(0)

    try:
        for _ in range(steps):
            await market_data.publish_step()
            await asyncio.sleep(0)
            if speed > 0:
                await asyncio.sleep(1.0 / (settings.market_data.tick_rate_hz * speed))
    finally:
        await pricing.stop()
        await bus.close()

    print("MiniEdge M2 pricing demo")
    print(f"seed={seed} steps={steps} speed={speed}")
    print(
        "ETF      iNAV       Fair      Bid       Ask    HalfSprd  "
        "Base     Vol     Size    Skew  Stale(ms)  Signal"
    )
    for symbol in sorted(pricing.latest_quotes):
        quote = pricing.latest_quotes[symbol]
        signal = pricing.latest_signals.get(symbol)
        signal_text = "NONE"
        if signal is not None and signal.direction is not CreationRedemptionAction.NONE:
            signal_text = (
                f"{signal.direction.value}:{signal.estimated_edge_bps:.2f}bp"
            )
        print(
            f"{symbol:<5} "
            f"{quote.inav:9.4f} {quote.fair_value:9.4f} "
            f"{quote.bid:9.4f} {quote.ask:9.4f} "
            f"{quote.half_spread:9.5f} "
            f"{quote.base_spread_component:7.5f} "
            f"{quote.vol_component:7.5f} "
            f"{quote.size_component:7.5f} "
            f"{quote.inventory_skew:7.5f} "
            f"{quote.staleness_ms:10d}  {signal_text}"
        )


def main() -> None:
    """Parse CLI flags and run the async demo."""
    parser = argparse.ArgumentParser(description="Run the MiniEdge M2 pricing demo.")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--steps", type=int, default=8)
    parser.add_argument("--speed", type=float, default=500.0)
    args = parser.parse_args()
    asyncio.run(run_demo(seed=args.seed, steps=args.steps, speed=args.speed))


if __name__ == "__main__":
    main()
