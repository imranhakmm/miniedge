"""Tests for deterministic synthetic market data."""

from datetime import UTC, datetime

import pytest

from miniedge.bus import InProcessBus
from miniedge.bus.topics import MARKET_TICKS
from miniedge.marketdata import MarketDataService, SyntheticMarketModel
from miniedge.refdata import load_instruments
from miniedge.schemas import InstrumentKind, MarketTick, Settings
from miniedge.schemas.config import InstrumentUniverse


def test_synthetic_market_model_is_deterministic(
    project_root, settings: Settings
) -> None:
    """Two models with the same seed produce identical synthetic prices."""
    instruments = load_instruments(project_root / "config" / "instruments.yaml")
    start = datetime(2026, 1, 2, 8, 0, tzinfo=UTC)
    first = SyntheticMarketModel(instruments, settings, seed=123, start_ts=start)
    second = SyntheticMarketModel(instruments, settings, seed=123, start_ts=start)

    first_batches = [first.next_batch() for _ in range(3)]
    second_batches = [second.next_batch() for _ in range(3)]

    first_mids = [
        (tick.ticker, round(tick.mid, 10))
        for batch in first_batches
        for tick in batch.constituent_ticks + batch.etf_ticks
    ]
    second_mids = [
        (tick.ticker, round(tick.mid, 10))
        for batch in second_batches
        for tick in batch.constituent_ticks + batch.etf_ticks
    ]
    assert first_mids == second_mids


@pytest.mark.asyncio
async def test_marketdata_service_publishes_constituent_ticks(
    project_root, settings: Settings
) -> None:
    """The async service publishes generated constituent ticks to the bus."""
    instruments = load_instruments(project_root / "config" / "instruments.yaml")
    bus = InProcessBus()
    subscription = bus.subscribe(MARKET_TICKS, MarketTick)
    service = MarketDataService(bus, instruments, settings, seed=5)

    await service.publish_step()
    tick = await anext(subscription)
    await bus.close()

    assert tick.instrument_kind is InstrumentKind.CONSTITUENT
    assert tick.bid < tick.mid < tick.ask


def test_marketdata_batch_contains_required_fx_and_etf_tape(
    project_root, settings: Settings
) -> None:
    """Each step contains FX rates and ETF tape prices needed by pricing."""
    instruments: InstrumentUniverse = load_instruments(project_root / "config" / "instruments.yaml")
    model = SyntheticMarketModel(
        instruments,
        settings,
        seed=7,
        start_ts=datetime(2026, 1, 2, 8, 0, tzinfo=UTC),
    )

    batch = model.next_batch()

    assert {rate.pair for rate in batch.fx_rates} >= {"EURUSD", "GBPUSD"}
    assert len(batch.etf_ticks) == len(instruments.instruments)
    assert all(tick.instrument_kind is InstrumentKind.ETF for tick in batch.etf_ticks)
