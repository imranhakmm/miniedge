"""Named scenario definitions for the final MiniEdge harness."""

from __future__ import annotations

from dataclasses import dataclass

from miniedge.schemas import Settings, Side


@dataclass(frozen=True)
class Scenario:
    """Scenario configuration and hypothesis for one compressed trading day."""

    name: str
    hypothesis: str
    market_vol_multiplier: float = 1.0
    premium_vol_multiplier: float = 1.0
    spread_multiplier: float = 1.0
    rfq_probability: float = 0.45
    venue_flow_probability: float = 0.35
    forced_client_side: Side | None = None
    forced_rfq_every_steps: int = 0
    forced_rfq_quantity: int = 0
    dislocation: bool = False

    def apply(self, settings: Settings) -> Settings:
        """Return settings with scenario-specific deterministic overrides."""
        market_data = settings.market_data.model_copy(
            update={
                "market_vol_bps_per_sqrt_day": settings.market_data.market_vol_bps_per_sqrt_day
                * self.market_vol_multiplier,
                "etf_premium_vol_bps_per_sqrt_day": settings.market_data.etf_premium_vol_bps_per_sqrt_day
                * self.premium_vol_multiplier,
            }
        )
        clientsim = settings.clientsim.model_copy(
            update={
                "rfq_probability": self.rfq_probability,
                "venue_flow_probability": self.venue_flow_probability,
            }
        )
        spread = settings.spread.model_copy(
            update={
                "base_spread_bps": {
                    tier: bps * self.spread_multiplier
                    for tier, bps in settings.spread.base_spread_bps.items()
                }
            }
        )
        return settings.model_copy(
            update={"market_data": market_data, "clientsim": clientsim, "spread": spread}
        )


SCENARIOS: dict[str, Scenario] = {
    "calm_market": Scenario(
        name="calm_market",
        hypothesis=(
            "Low volatility and balanced client flow should produce tight quotes, modest "
            "inventory, and only occasional create/redeem signals."
        ),
        market_vol_multiplier=0.55,
        premium_vol_multiplier=0.45,
        rfq_probability=0.35,
        venue_flow_probability=0.25,
    ),
    "vol_spike": Scenario(
        name="vol_spike",
        hypothesis=(
            "A higher market-factor volatility regime should increase realised basket vol, "
            "widen quoted half-spreads, and make adverse-selection markout more visible."
        ),
        market_vol_multiplier=4.0,
        premium_vol_multiplier=1.6,
        spread_multiplier=1.35,
        rfq_probability=0.45,
        venue_flow_probability=0.45,
    ),
    "inventory_squeeze": Scenario(
        name="inventory_squeeze",
        hypothesis=(
            "One-sided client buying should force the desk short; published inventory then "
            "skews quotes upward to attract offsetting client sells and regulate exposure."
        ),
        market_vol_multiplier=0.8,
        premium_vol_multiplier=0.8,
        rfq_probability=0.55,
        venue_flow_probability=0.25,
        forced_client_side=Side.BUY,
        forced_rfq_every_steps=3,
        forced_rfq_quantity=300_000,
    ),
    "wide_basket_dislocation": Scenario(
        name="wide_basket_dislocation",
        hypothesis=(
            "A forced ETF tape premium and constituent gap should create visible iNAV/tape "
            "dislocation, fire AP create/redeem signals, and surface staleness risk."
        ),
        market_vol_multiplier=1.5,
        premium_vol_multiplier=5.0,
        rfq_probability=0.35,
        venue_flow_probability=0.35,
        dislocation=True,
    ),
}


def get_scenario(name: str) -> Scenario:
    """Return a configured scenario or raise a helpful error."""
    try:
        return SCENARIOS[name]
    except KeyError as exc:
        names = ", ".join(sorted(SCENARIOS))
        raise KeyError(f"unknown scenario {name!r}; choose one of: {names}") from exc
