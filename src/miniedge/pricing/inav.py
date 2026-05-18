"""Incremental ETF iNAV calculation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from miniedge.marketdata.model import derive_beta
from miniedge.schemas import FxRate, INAVSnapshot, InstrumentKind, MarketTick, Settings
from miniedge.schemas.base import LatencyStamp
from miniedge.schemas.config import InstrumentUniverse


@dataclass(frozen=True)
class ConstituentPrice:
    """Latest mid price and timestamp for one basket constituent."""

    mid: float
    currency: str
    ts: datetime
    market_factor: float | None


@dataclass(frozen=True)
class INAVCalculation:
    """iNAV snapshot plus pricing metadata needed by fair-value and spread models."""

    snapshot: INAVSnapshot
    aggregate_beta: float
    latest_market_factor: float | None


class INAVCalculator:
    """Maintains latest constituent state and revalues only impacted ETFs."""

    def __init__(
        self,
        instruments: InstrumentUniverse,
        settings: Settings,
        seed: int,
    ) -> None:
        self._instruments = {instrument.symbol: instrument for instrument in instruments.instruments}
        self._constituent_to_etfs = self._build_constituent_index(instruments)
        self._fx_pair_to_etfs = self._build_fx_index(instruments)
        self._latest_prices: dict[str, ConstituentPrice] = {}
        self._fx_rates: dict[str, FxRate] = {}
        self._settings = settings
        self._seed = seed

    def process_tick(self, tick: MarketTick) -> tuple[INAVCalculation, ...]:
        """Update one constituent and revalue only ETFs containing it."""
        if tick.instrument_kind is not InstrumentKind.CONSTITUENT:
            return ()
        self._latest_prices[tick.ticker] = ConstituentPrice(
            mid=tick.mid,
            currency=tick.currency,
            ts=tick.ts,
            market_factor=tick.market_factor,
        )
        calculations: list[INAVCalculation] = []
        for etf in self._constituent_to_etfs.get(tick.ticker, ()):
            calculation = self.revalue_etf(
                etf,
                now=tick.ts,
                correlation_id=tick.correlation_id,
                latency=tick.latency,
            )
            if calculation is not None:
                calculations.append(calculation)
        return tuple(calculations)

    def process_fx(self, fx_rate: FxRate) -> tuple[INAVCalculation, ...]:
        """Update an FX rate and revalue ETFs whose baskets need that pair."""
        self._fx_rates[fx_rate.pair] = fx_rate
        calculations: list[INAVCalculation] = []
        for etf in self._fx_pair_to_etfs.get(fx_rate.pair, ()):
            calculation = self.revalue_etf(
                etf,
                now=fx_rate.ts,
                correlation_id=fx_rate.correlation_id,
                latency=fx_rate.latency,
            )
            if calculation is not None:
                calculations.append(calculation)
        return tuple(calculations)

    def revalue_etf(
        self,
        etf: str,
        *,
        now: datetime,
        correlation_id: str,
        latency: tuple[LatencyStamp, ...],
    ) -> INAVCalculation | None:
        """Calculate one ETF iNAV from latest available constituent and FX state."""
        instrument = self._instruments[etf]
        basket_value = 0.0
        raw_value = 0.0
        contributing = 0
        oldest_ts: datetime | None = None
        weighted_beta = 0.0
        weighted_notional = 0.0
        latest_market_factor: float | None = None

        for leg in instrument.basket:
            price = self._latest_prices.get(leg.ticker)
            if price is None:
                continue
            fx_rate = self.fx_to_listing(price.currency, instrument.listing_currency)
            if fx_rate is None:
                continue
            raw_leg_value = price.mid * leg.shares_per_unit
            leg_value = raw_leg_value * fx_rate
            basket_value += leg_value
            raw_value += raw_leg_value
            contributing += 1
            oldest_ts = price.ts if oldest_ts is None else min(oldest_ts, price.ts)
            beta = derive_beta(leg.ticker, self._settings, self._seed)
            weighted_beta += beta * leg_value
            weighted_notional += leg_value
            if price.market_factor is not None:
                latest_market_factor = price.market_factor

        if contributing == 0 or oldest_ts is None:
            return None

        inav = (basket_value + instrument.cash_component) / instrument.creation_unit_size
        staleness_ms = max(0, int((now - oldest_ts).total_seconds() * 1_000))
        fx_rate_used = 1.0 if raw_value == 0.0 else basket_value / raw_value
        aggregate_beta = 1.0 if weighted_notional == 0.0 else weighted_beta / weighted_notional
        snapshot = INAVSnapshot(
            etf=instrument.symbol,
            basket_value=basket_value,
            inav=inav,
            cash_component=instrument.cash_component,
            fx_rate_used=fx_rate_used,
            listing_currency=instrument.listing_currency,
            staleness_ms=staleness_ms,
            constituent_count=contributing,
            expected_constituents=len(instrument.basket),
            ts=now,
            correlation_id=correlation_id,
            latency=latency,
        )
        return INAVCalculation(
            snapshot=snapshot,
            aggregate_beta=aggregate_beta,
            latest_market_factor=latest_market_factor,
        )

    def fx_to_listing(self, base_currency: str, listing_currency: str) -> float | None:
        """Return the latest conversion rate into the ETF listing currency."""
        if base_currency == listing_currency:
            return 1.0
        direct_pair = f"{base_currency}{listing_currency}"
        direct = self._fx_rates.get(direct_pair)
        if direct is not None:
            return direct.rate
        reverse_pair = f"{listing_currency}{base_currency}"
        reverse = self._fx_rates.get(reverse_pair)
        if reverse is not None:
            return 1.0 / reverse.rate
        return None

    @staticmethod
    def _build_constituent_index(instruments: InstrumentUniverse) -> dict[str, tuple[str, ...]]:
        index: dict[str, list[str]] = {}
        for instrument in instruments.instruments:
            for leg in instrument.basket:
                index.setdefault(leg.ticker, []).append(instrument.symbol)
        return {ticker: tuple(sorted(symbols)) for ticker, symbols in index.items()}

    @staticmethod
    def _build_fx_index(instruments: InstrumentUniverse) -> dict[str, tuple[str, ...]]:
        index: dict[str, list[str]] = {}
        for instrument in instruments.instruments:
            for leg in instrument.basket:
                if leg.currency == instrument.listing_currency:
                    continue
                pair = f"{leg.currency}{instrument.listing_currency}"
                index.setdefault(pair, []).append(instrument.symbol)
        return {pair: tuple(sorted(set(symbols))) for pair, symbols in index.items()}
