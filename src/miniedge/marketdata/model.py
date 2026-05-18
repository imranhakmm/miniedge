"""Deterministic synthetic market-data factor model."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from math import exp, sqrt

import numpy as np

from miniedge.common.latency import stamp_emitted
from miniedge.schemas import FxRate, InstrumentKind, MarketTick, Settings
from miniedge.schemas.config import InstrumentConfig, InstrumentUniverse

DEFAULT_FX_RATES: dict[tuple[str, str], float] = {
    ("EUR", "USD"): 1.09,
    ("GBP", "USD"): 1.27,
    ("JPY", "USD"): 0.0067,
    ("CAD", "USD"): 0.74,
    ("AUD", "USD"): 0.66,
    ("USD", "GBP"): 0.79,
}


@dataclass
class ConstituentState:
    """Mutable state for one synthetic basket constituent."""

    ticker: str
    currency: str
    price: float
    beta: float
    idiosyncratic_vol: float


@dataclass
class FXState:
    """Mutable state for one synthetic FX pair."""

    base_currency: str
    quote_currency: str
    rate: float

    @property
    def pair(self) -> str:
        """Return the conventional six-character pair."""
        return f"{self.base_currency}{self.quote_currency}"


@dataclass
class ETFTapeState:
    """Synthetic ETF tape price with mean-reverting premium/discount."""

    symbol: str
    currency: str
    proxy_price: float
    aggregate_beta: float
    premium: float = 0.0


@dataclass(frozen=True)
class MarketDataBatch:
    """One deterministic market-data step."""

    step: int
    ts: datetime
    market_factor: float
    fx_rates: tuple[FxRate, ...]
    constituent_ticks: tuple[MarketTick, ...]
    etf_ticks: tuple[MarketTick, ...]


def deterministic_unit(seed: int, key: str, salt: str) -> float:
    """Map a key to a deterministic unit interval value independent of hash randomisation."""
    import hashlib

    digest = hashlib.sha256(f"{seed}:{salt}:{key}".encode()).digest()
    integer = int.from_bytes(digest[:8], "big")
    return integer / float(2**64 - 1)


def derive_beta(ticker: str, settings: Settings, seed: int) -> float:
    """Derive a stable constituent beta from the configured range."""
    unit = deterministic_unit(seed, ticker, "beta")
    span = settings.market_data.beta_max - settings.market_data.beta_min
    return settings.market_data.beta_min + span * unit


def derive_idiosyncratic_vol(ticker: str, settings: Settings, seed: int) -> float:
    """Derive a stable idiosyncratic daily volatility from the configured range."""
    unit = deterministic_unit(seed, ticker, "idio")
    low = settings.market_data.idiosyncratic_vol_min_bps / 10_000.0
    high = settings.market_data.idiosyncratic_vol_max_bps / 10_000.0
    return low + (high - low) * unit


class SyntheticMarketModel:
    """Correlated GBM constituent model plus FX and ETF tape generators."""

    def __init__(
        self,
        instruments: InstrumentUniverse,
        settings: Settings,
        seed: int,
        start_ts: datetime,
    ) -> None:
        self._instruments = instruments
        self._settings = settings
        self._seed = seed
        self._rng = np.random.default_rng(seed)
        self._start_ts = start_ts
        self._step = 0
        self._market_factor = 0.0
        self._constituents = self._build_constituents()
        self._fx = self._build_fx_states()
        self._etf_tapes = self._build_etf_tapes()

    @property
    def market_factor(self) -> float:
        """Current cumulative log market factor."""
        return self._market_factor

    def next_batch(self) -> MarketDataBatch:
        """Advance the synthetic market by one tick and return publishable messages."""
        step = self._step
        ts = self._start_ts + timedelta(seconds=step * self._dt_seconds)
        dt_days = self._dt_days
        sqrt_dt = sqrt(dt_days)
        drift = self._settings.market_data.drift_bps_per_day / 10_000.0 * dt_days
        sigma_f = self._settings.market_data.market_vol_bps_per_sqrt_day / 10_000.0
        factor_return = drift + self._normal(0.0, sigma_f * sqrt_dt)
        self._market_factor += factor_return

        fx_rates = self._advance_fx(ts, step, sqrt_dt)
        constituent_ticks = self._advance_constituents(ts, step, factor_return, sqrt_dt)
        etf_ticks = self._advance_etf_tapes(ts, step, factor_return, sqrt_dt)
        self._step += 1
        return MarketDataBatch(
            step=step,
            ts=ts,
            market_factor=self._market_factor,
            fx_rates=fx_rates,
            constituent_ticks=constituent_ticks,
            etf_ticks=etf_ticks,
        )

    @property
    def _dt_seconds(self) -> float:
        return 1.0 / self._settings.market_data.tick_rate_hz

    @property
    def _dt_days(self) -> float:
        return self._dt_seconds / self._settings.market_data.trading_day_seconds

    def _normal(self, mean: float, std: float) -> float:
        return float(self._rng.normal(mean, std))

    def _build_constituents(self) -> dict[str, ConstituentState]:
        states: dict[str, ConstituentState] = {}
        for instrument in self._instruments.instruments:
            for leg in instrument.basket:
                if leg.ticker in states:
                    continue
                states[leg.ticker] = ConstituentState(
                    ticker=leg.ticker,
                    currency=leg.currency,
                    price=leg.initial_price,
                    beta=derive_beta(leg.ticker, self._settings, self._seed),
                    idiosyncratic_vol=derive_idiosyncratic_vol(
                        leg.ticker, self._settings, self._seed
                    ),
                )
        return dict(sorted(states.items()))

    def _build_fx_states(self) -> dict[str, FXState]:
        pairs: dict[str, FXState] = {}
        for instrument in self._instruments.instruments:
            for leg in instrument.basket:
                if leg.currency == instrument.listing_currency:
                    continue
                pair_key = f"{leg.currency}{instrument.listing_currency}"
                pairs[pair_key] = FXState(
                    base_currency=leg.currency,
                    quote_currency=instrument.listing_currency,
                    rate=initial_fx_rate(leg.currency, instrument.listing_currency),
                )
        return dict(sorted(pairs.items()))

    def _build_etf_tapes(self) -> dict[str, ETFTapeState]:
        tapes: dict[str, ETFTapeState] = {}
        for instrument in self._instruments.instruments:
            tapes[instrument.symbol] = ETFTapeState(
                symbol=instrument.symbol,
                currency=instrument.listing_currency,
                proxy_price=self._initial_inav(instrument),
                aggregate_beta=self._aggregate_beta(instrument),
            )
        return dict(sorted(tapes.items()))

    def _initial_inav(self, instrument: InstrumentConfig) -> float:
        basket_value = 0.0
        for leg in instrument.basket:
            fx_rate = 1.0
            if leg.currency != instrument.listing_currency:
                fx_rate = initial_fx_rate(leg.currency, instrument.listing_currency)
            basket_value += leg.initial_price * leg.shares_per_unit * fx_rate
        return (basket_value + instrument.cash_component) / instrument.creation_unit_size

    def _aggregate_beta(self, instrument: InstrumentConfig) -> float:
        weighted_beta = 0.0
        total_notional = 0.0
        for leg in instrument.basket:
            state = self._constituents[leg.ticker]
            notional = leg.initial_price * leg.shares_per_unit
            weighted_beta += state.beta * notional
            total_notional += notional
        if total_notional == 0.0:
            return 1.0
        return weighted_beta / total_notional

    def _advance_fx(self, ts: datetime, step: int, sqrt_dt: float) -> tuple[FxRate, ...]:
        sigma = self._settings.market_data.fx_vol_bps_per_sqrt_day / 10_000.0
        rates: list[FxRate] = []
        for pair, state in self._fx.items():
            state.rate *= exp(self._normal(0.0, sigma * sqrt_dt))
            rates.append(
                FxRate(
                    pair=pair,
                    base_currency=state.base_currency,
                    quote_currency=state.quote_currency,
                    rate=state.rate,
                    ts=ts,
                    correlation_id=f"cid-md-{self._seed}-{step}-{pair}",
                    latency=(stamp_emitted("marketdata.fx", at=ts),),
                )
            )
        return tuple(rates)

    def _advance_constituents(
        self, ts: datetime, step: int, factor_return: float, sqrt_dt: float
    ) -> tuple[MarketTick, ...]:
        ticks: list[MarketTick] = []
        spread_bps = self._settings.market_data.default_spread_bps
        for ticker, state in self._constituents.items():
            idio_return = self._normal(0.0, state.idiosyncratic_vol * sqrt_dt)
            state.price *= exp(state.beta * factor_return + idio_return)
            ticks.append(
                _make_tick(
                    ticker=ticker,
                    kind=InstrumentKind.CONSTITUENT,
                    mid=state.price,
                    currency=state.currency,
                    spread_bps=spread_bps,
                    ts=ts,
                    correlation_id=f"cid-md-{self._seed}-{step}-{ticker}",
                    market_factor=self._market_factor,
                    latency_hop="marketdata.tick",
                )
            )
        return tuple(ticks)

    def _advance_etf_tapes(
        self, ts: datetime, step: int, factor_return: float, sqrt_dt: float
    ) -> tuple[MarketTick, ...]:
        ticks: list[MarketTick] = []
        theta = self._settings.market_data.etf_premium_mean_reversion
        sigma_prem = self._settings.market_data.etf_premium_vol_bps_per_sqrt_day / 10_000.0
        spread_bps = self._settings.market_data.etf_tape_spread_bps
        for symbol, state in self._etf_tapes.items():
            state.proxy_price *= exp(state.aggregate_beta * factor_return)
            state.premium += -theta * state.premium * self._dt_days
            state.premium += self._normal(0.0, sigma_prem * sqrt_dt)
            mid = max(0.01, state.proxy_price * (1.0 + state.premium))
            ticks.append(
                _make_tick(
                    ticker=symbol,
                    kind=InstrumentKind.ETF,
                    mid=mid,
                    currency=state.currency,
                    spread_bps=spread_bps,
                    ts=ts,
                    correlation_id=f"cid-md-{self._seed}-{step}-{symbol}-ETF",
                    market_factor=self._market_factor,
                    latency_hop="marketdata.etf_tape",
                )
            )
        return tuple(ticks)


def initial_fx_rate(base_currency: str, quote_currency: str) -> float:
    """Return a deterministic seed FX rate for a required synthetic pair."""
    if base_currency == quote_currency:
        return 1.0
    direct = DEFAULT_FX_RATES.get((base_currency, quote_currency))
    if direct is not None:
        return direct
    reverse = DEFAULT_FX_RATES.get((quote_currency, base_currency))
    if reverse is not None:
        return 1.0 / reverse
    return 1.0


def _make_tick(
    *,
    ticker: str,
    kind: InstrumentKind,
    mid: float,
    currency: str,
    spread_bps: float,
    ts: datetime,
    correlation_id: str,
    market_factor: float,
    latency_hop: str,
) -> MarketTick:
    half_spread = mid * spread_bps / 20_000.0
    return MarketTick(
        ticker=ticker,
        instrument_kind=kind,
        bid=max(0.0001, mid - half_spread),
        ask=mid + half_spread,
        currency=currency,
        ts=ts,
        correlation_id=correlation_id,
        market_factor=market_factor,
        latency=(stamp_emitted(latency_hop, at=ts),),
    )
