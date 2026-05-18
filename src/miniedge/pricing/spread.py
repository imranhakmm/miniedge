"""Fully decomposed ETF spread model."""

from __future__ import annotations

from dataclasses import dataclass
from math import log, sqrt

from miniedge.schemas import Settings
from miniedge.schemas.config import InstrumentConfig


@dataclass(frozen=True)
class SpreadResult:
    """Named price-unit components of a quote half-spread."""

    base_spread_component: float
    vol_component: float
    size_component: float
    half_spread: float
    inventory_skew: float
    volatility_multiplier: float
    size_factor: float


class EWMABasketVolatility:
    """Streaming EWMA realised volatility tracker for ETF iNAV returns."""

    def __init__(self, decay: float) -> None:
        self._decay = decay
        self._variance_by_etf: dict[str, float] = {}
        self._last_inav_by_etf: dict[str, float] = {}

    def update(self, etf: str, inav: float) -> float:
        """Update EWMA vol from the latest iNAV and return current volatility."""
        previous = self._last_inav_by_etf.get(etf)
        self._last_inav_by_etf[etf] = inav
        if previous is None or previous <= 0.0:
            return sqrt(self._variance_by_etf.get(etf, 0.0))
        realised_return = log(inav / previous)
        previous_variance = self._variance_by_etf.get(etf, 0.0)
        variance = self._decay * previous_variance + (1.0 - self._decay) * realised_return**2
        self._variance_by_etf[etf] = variance
        return sqrt(variance)

    def get(self, etf: str) -> float:
        """Return the latest EWMA volatility for an ETF."""
        return sqrt(self._variance_by_etf.get(etf, 0.0))


class SpreadModel:
    """Computes base, volatility, size, and inventory terms for ETF quotes."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def compute(
        self,
        *,
        instrument: InstrumentConfig,
        fair_value: float,
        quote_clip_size: int,
        ewma_basket_vol: float,
        net_inventory: int,
    ) -> SpreadResult:
        """Return a spread decomposition in price units."""
        base_bps = self._settings.spread.base_spread_bps[instrument.liquidity_tier]
        base_component = fair_value * base_bps / 10_000.0
        vol_multiplier = clamp(
            ewma_basket_vol / self._settings.spread.reference_vol,
            self._settings.spread.vol_floor,
            self._settings.spread.vol_cap,
        )
        size_factor = self._settings.spread.size_alpha * (
            quote_clip_size / instrument.adv_shares
        )
        half_spread = base_component * vol_multiplier * (1.0 + size_factor)
        vol_component = base_component * (vol_multiplier - 1.0)
        size_component = base_component * vol_multiplier * size_factor
        inventory_ratio = clamp(net_inventory / instrument.inventory_limit, -1.0, 1.0)
        raw_inventory_skew = (
            fair_value * self._settings.spread.inventory_skew_bps / 10_000.0 * inventory_ratio
        )
        max_abs_skew = half_spread * 0.80
        inventory_skew = clamp(raw_inventory_skew, -max_abs_skew, max_abs_skew)
        return SpreadResult(
            base_spread_component=base_component,
            vol_component=vol_component,
            size_component=size_component,
            half_spread=half_spread,
            inventory_skew=inventory_skew,
            volatility_multiplier=vol_multiplier,
            size_factor=size_factor,
        )


def clamp(value: float, lower: float, upper: float) -> float:
    """Clamp a numeric value inside inclusive bounds."""
    return min(max(value, lower), upper)
