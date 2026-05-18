"""Tests for iNAV, spread, RFQ pricing, and AP signals."""

from datetime import UTC, datetime, timedelta

import pytest

from miniedge.marketdata import SyntheticMarketModel
from miniedge.pricing import INAVCalculator, PricingEngine, SpreadModel
from miniedge.pricing.signals import compute_creation_redemption_signal
from miniedge.schemas import (
    ClientTier,
    CreationRedemptionAction,
    FxRate,
    InstrumentKind,
    InventoryState,
    MarketTick,
    Settings,
    Side,
)
from miniedge.schemas.config import InstrumentConfig, InstrumentUniverse


def _tick(ticker: str, price: float, currency: str, ts: datetime) -> MarketTick:
    return MarketTick(
        ticker=ticker,
        instrument_kind=InstrumentKind.CONSTITUENT,
        bid=price,
        ask=price,
        currency=currency,
        ts=ts,
        market_factor=0.0,
        correlation_id=f"cid-test-{ticker}",
    )


def _feed_instrument(
    calculator: INAVCalculator, instrument: InstrumentConfig, ts: datetime
):
    last = None
    for leg in instrument.basket:
        outputs = calculator.process_tick(_tick(leg.ticker, leg.initial_price, leg.currency, ts))
        if outputs:
            last = outputs[-1]
    assert last is not None
    return last


def test_inav_math_exact_for_usd_basket(
    project_root, settings: Settings
) -> None:
    """A hand-computed USD basket reproduces iNAV exactly."""
    from miniedge.refdata import load_instruments

    instruments = load_instruments(project_root / "config" / "instruments.yaml")
    instrument = next(item for item in instruments.instruments if item.symbol == "MEGA")
    calculator = INAVCalculator(instruments, settings, seed=7)
    ts = datetime(2026, 1, 2, 8, 0, tzinfo=UTC)

    calculation = _feed_instrument(calculator, instrument, ts)
    expected_basket = sum(leg.initial_price * leg.shares_per_unit for leg in instrument.basket)
    expected_inav = (expected_basket + instrument.cash_component) / instrument.creation_unit_size

    assert calculation.snapshot.basket_value == pytest.approx(expected_basket)
    assert calculation.snapshot.inav == pytest.approx(expected_inav)
    assert calculation.snapshot.constituent_count == len(instrument.basket)


def test_inav_fx_conversion_is_applied(
    project_root, settings: Settings
) -> None:
    """Non-listing-currency constituents are converted into ETF listing currency."""
    from miniedge.refdata import load_instruments

    instruments = load_instruments(project_root / "config" / "instruments.yaml")
    instrument = next(item for item in instruments.instruments if item.symbol == "BOND")
    calculator = INAVCalculator(instruments, settings, seed=7)
    ts = datetime(2026, 1, 2, 8, 0, tzinfo=UTC)
    calculator.process_fx(
        FxRate(pair="EURUSD", base_currency="EUR", quote_currency="USD", rate=1.20, ts=ts)
    )
    calculator.process_fx(
        FxRate(pair="GBPUSD", base_currency="GBP", quote_currency="USD", rate=1.40, ts=ts)
    )

    calculation = _feed_instrument(calculator, instrument, ts)
    expected_basket = 0.0
    for leg in instrument.basket:
        fx = {"USD": 1.0, "EUR": 1.20, "GBP": 1.40}[leg.currency]
        expected_basket += leg.initial_price * leg.shares_per_unit * fx

    assert calculation.snapshot.basket_value == pytest.approx(expected_basket)
    assert calculation.snapshot.fx_rate_used > 1.0


def test_staleness_increases_with_time_since_oldest_tick(
    project_root, settings: Settings
) -> None:
    """ETF staleness is the age of the oldest contributing basket leg."""
    from miniedge.refdata import load_instruments

    instruments = load_instruments(project_root / "config" / "instruments.yaml")
    instrument = next(item for item in instruments.instruments if item.symbol == "MEGA")
    calculator = INAVCalculator(instruments, settings, seed=7)
    ts = datetime(2026, 1, 2, 8, 0, tzinfo=UTC)
    first = _feed_instrument(calculator, instrument, ts)
    later = calculator.revalue_etf(
        "MEGA",
        now=ts + timedelta(seconds=3),
        correlation_id="cid-later",
        latency=(),
    )

    assert first.snapshot.staleness_ms == 0
    assert later is not None
    assert later.snapshot.staleness_ms == 3000


def test_spread_terms_widen_for_vol_and_size(
    refdata, settings: Settings
) -> None:
    """Higher EWMA vol and larger clip size widen the half-spread."""
    instrument = refdata.get_instrument("MEGA")
    model = SpreadModel(settings)

    low_vol = model.compute(
        instrument=instrument,
        fair_value=100.0,
        quote_clip_size=10_000,
        ewma_basket_vol=settings.spread.reference_vol,
        net_inventory=0,
    )
    high_vol = model.compute(
        instrument=instrument,
        fair_value=100.0,
        quote_clip_size=10_000,
        ewma_basket_vol=settings.spread.reference_vol * 3.0,
        net_inventory=0,
    )
    large_clip = model.compute(
        instrument=instrument,
        fair_value=100.0,
        quote_clip_size=250_000,
        ewma_basket_vol=settings.spread.reference_vol,
        net_inventory=0,
    )

    assert high_vol.half_spread > low_vol.half_spread
    assert large_clip.half_spread > low_vol.half_spread
    assert high_vol.vol_component > low_vol.vol_component
    assert large_clip.size_component > low_vol.size_component


def test_inventory_skew_moves_quote_without_widening(refdata, settings: Settings) -> None:
    """Positive inventory shifts both sides down while preserving bid/ask width."""
    instrument = refdata.get_instrument("MEGA")
    model = SpreadModel(settings)
    flat = model.compute(
        instrument=instrument,
        fair_value=100.0,
        quote_clip_size=10_000,
        ewma_basket_vol=settings.spread.reference_vol,
        net_inventory=0,
    )
    long = model.compute(
        instrument=instrument,
        fair_value=100.0,
        quote_clip_size=10_000,
        ewma_basket_vol=settings.spread.reference_vol,
        net_inventory=instrument.inventory_limit,
    )

    flat_bid = 100.0 - flat.half_spread - flat.inventory_skew
    flat_ask = 100.0 + flat.half_spread - flat.inventory_skew
    long_bid = 100.0 - long.half_spread - long.inventory_skew
    long_ask = 100.0 + long.half_spread - long.inventory_skew

    assert long.inventory_skew > 0
    assert long_bid < flat_bid
    assert long_ask < flat_ask
    assert long_ask - long_bid == pytest.approx(flat_ask - flat_bid)


def test_quote_invariant_holds_under_inventory_skew(
    project_root, settings: Settings
) -> None:
    """Generated quotes keep fair value inside the market even with inventory skew."""
    from miniedge.refdata import load_instruments

    instruments = load_instruments(project_root / "config" / "instruments.yaml")
    engine = PricingEngine(None, instruments, settings, seed=7)
    instrument = next(item for item in instruments.instruments if item.symbol == "MEGA")
    engine.process_inventory(
        InventoryState(etf="MEGA", net_qty=instrument.inventory_limit, limit=instrument.inventory_limit)
    )
    ts = datetime(2026, 1, 2, 8, 0, tzinfo=UTC)

    for leg in instrument.basket:
        outputs = engine.process_market_tick(_tick(leg.ticker, leg.initial_price, leg.currency, ts))

    quote = outputs.quotes[-1]
    assert quote.bid < quote.fair_value < quote.ask
    assert quote.bid < quote.ask


def test_rfq_price_monotonicity_tiers_and_symmetry(
    project_root, settings: Settings
) -> None:
    """RFQ prices worsen with size, improve with tier, and are symmetric at zero skew."""
    from miniedge.refdata import load_instruments

    instruments = load_instruments(project_root / "config" / "instruments.yaml")
    engine = PricingEngine(None, instruments, settings, seed=7)
    instrument = next(item for item in instruments.instruments if item.symbol == "MEGA")
    ts = datetime(2026, 1, 2, 8, 0, tzinfo=UTC)
    for leg in instrument.basket:
        engine.process_market_tick(_tick(leg.ticker, leg.initial_price, leg.currency, ts))

    small = engine.price_rfq("MEGA", Side.BUY, 10_000, ClientTier.TIER_2)
    large = engine.price_rfq("MEGA", Side.BUY, 500_000, ClientTier.TIER_2)
    tier_1 = engine.price_rfq("MEGA", Side.BUY, 100_000, ClientTier.TIER_1)
    tier_3 = engine.price_rfq("MEGA", Side.BUY, 100_000, ClientTier.TIER_3)
    buy = engine.price_rfq("MEGA", Side.BUY, 100_000, ClientTier.TIER_2)
    sell = engine.price_rfq("MEGA", Side.SELL, 100_000, ClientTier.TIER_2)

    assert large.quoted_price > small.quoted_price
    assert tier_1.quoted_price < tier_3.quoted_price
    assert buy.quoted_price + sell.quoted_price == pytest.approx(2.0 * buy.fair_value)


def test_creation_redemption_decisions(refdata, settings: Settings) -> None:
    """Forced premium/discount scenarios produce CREATE, REDEEM, or NONE."""
    instrument = refdata.get_instrument("MEGA")
    ts = datetime(2026, 1, 2, 8, 0, tzinfo=UTC)
    inav = 100.0
    cost = instrument.ap_creation_fee_bps + settings.spread.basket_execution_cost_bps

    create = compute_creation_redemption_signal(
        instrument=instrument,
        inav=inav,
        tape_mid=inav * (1.0 + (cost + 10.0) / 10_000.0),
        settings=settings,
        ts=ts,
        correlation_id="cid-create",
        latency=(),
    )
    redeem = compute_creation_redemption_signal(
        instrument=instrument,
        inav=inav,
        tape_mid=inav * (1.0 - (cost + 10.0) / 10_000.0),
        settings=settings,
        ts=ts,
        correlation_id="cid-redeem",
        latency=(),
    )
    none = compute_creation_redemption_signal(
        instrument=instrument,
        inav=inav,
        tape_mid=inav * (1.0 + 0.5 / 10_000.0),
        settings=settings,
        ts=ts,
        correlation_id="cid-none",
        latency=(),
    )

    assert create.direction is CreationRedemptionAction.CREATE
    assert redeem.direction is CreationRedemptionAction.REDEEM
    assert none.direction is CreationRedemptionAction.NONE


def test_pricing_stream_is_deterministic(
    project_root, settings: Settings
) -> None:
    """Same seed gives identical iNAV and quote streams."""
    from miniedge.refdata import load_instruments

    instruments: InstrumentUniverse = load_instruments(project_root / "config" / "instruments.yaml")

    def run(seed: int) -> tuple[tuple[str, str, float, float, float], ...]:
        model = SyntheticMarketModel(
            instruments,
            settings,
            seed=seed,
            start_ts=datetime(2026, 1, 2, 8, 0, tzinfo=UTC),
        )
        engine = PricingEngine(None, instruments, settings, seed=seed)
        rows: list[tuple[str, str, float, float, float]] = []
        for _ in range(2):
            batch = model.next_batch()
            for fx_rate in batch.fx_rates:
                engine.process_fx(fx_rate)
            for tick in batch.constituent_ticks:
                outputs = engine.process_market_tick(tick)
                for quote in outputs.quotes:
                    rows.append(
                        (
                            quote.etf,
                            quote.quote_id,
                            round(quote.inav, 8),
                            round(quote.bid, 8),
                            round(quote.ask, 8),
                        )
                    )
        return tuple(rows)

    assert run(99) == run(99)
