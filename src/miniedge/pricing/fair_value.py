"""Fair-value adjustment from iNAV and latest market-factor move."""

from miniedge.pricing.spread import clamp
from miniedge.schemas import Settings


class FairValueModel:
    """Applies a bounded staleness correction to iNAV."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._last_full_factor_by_etf: dict[str, float] = {}

    def compute(
        self,
        *,
        etf: str,
        inav: float,
        is_complete: bool,
        aggregate_beta: float,
        latest_market_factor: float | None,
    ) -> tuple[float, float]:
        """Return fair value and the price-unit drift adjustment."""
        if latest_market_factor is None:
            return inav, 0.0
        previous_factor = self._last_full_factor_by_etf.get(etf, latest_market_factor)
        factor_move = latest_market_factor - previous_factor
        cap = self._settings.spread.fair_value_drift_cap_bps / 10_000.0
        drift_return = clamp(aggregate_beta * factor_move, -cap, cap)
        drift_adjustment = inav * drift_return
        if is_complete:
            self._last_full_factor_by_etf[etf] = latest_market_factor
        return inav + drift_adjustment, drift_adjustment
