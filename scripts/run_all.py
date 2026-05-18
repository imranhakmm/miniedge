"""Foundation health runner for MiniEdge.

Later milestones expand this entry point into the full in-process trading-day
harness. In M1 it validates the real configuration and prints the deterministic
inputs that future services will consume.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from miniedge.refdata import ReferenceData, load_clients, load_instruments, load_settings
from miniedge.schemas import LiquidityTier


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    """Validate config and print the foundation state for a requested scenario."""
    parser = argparse.ArgumentParser(description="Run a MiniEdge scenario.")
    parser.add_argument("--scenario", default="calm_market")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--minutes", type=int, default=5)
    parser.add_argument("--speed", type=float, default=120.0)
    args = parser.parse_args()

    instruments = load_instruments(PROJECT_ROOT / "config" / "instruments.yaml")
    clients = load_clients(PROJECT_ROOT / "config" / "clients.yaml")
    settings = load_settings(PROJECT_ROOT / "config" / "settings.yaml")
    refdata = ReferenceData(instruments, clients)

    tier_counts = {
        tier.value: sum(
            1 for instrument in refdata.instruments() if instrument.liquidity_tier is tier
        )
        for tier in LiquidityTier
    }
    print("MiniEdge foundation health")
    print(f"scenario={args.scenario} seed={args.seed} minutes={args.minutes} speed={args.speed}")
    print(f"etfs={len(refdata.instruments())} clients={len(refdata.clients())}")
    print(f"tier_counts={tier_counts}")
    print(f"tick_rate_hz={settings.market_data.tick_rate_hz}")
    print(f"rfq_validity_ms={settings.rfq.validity_ms}")
    print("status=ready_for_m2_market_data_and_pricing")


if __name__ == "__main__":
    main()
