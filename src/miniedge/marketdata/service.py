"""Async market-data service that publishes synthetic ticks to the bus."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from miniedge.bus import AbstractBus
from miniedge.bus.topics import MARKET_ETF_TAPE, MARKET_FX, MARKET_TICKS
from miniedge.common.logging import get_logger
from miniedge.marketdata.model import MarketDataBatch, SyntheticMarketModel
from miniedge.schemas import Settings
from miniedge.schemas.config import InstrumentUniverse


class MarketDataService:
    """Publishes deterministic constituent, FX, and ETF tape ticks."""

    def __init__(
        self,
        bus: AbstractBus,
        instruments: InstrumentUniverse,
        settings: Settings,
        seed: int,
        start_ts: datetime | None = None,
    ) -> None:
        self._bus = bus
        self._settings = settings
        self._model = SyntheticMarketModel(
            instruments=instruments,
            settings=settings,
            seed=seed,
            start_ts=start_ts or datetime(2026, 1, 2, 8, 0, tzinfo=UTC),
        )
        self._logger = get_logger("miniedge.marketdata", service="marketdata")

    def generate_step(self) -> MarketDataBatch:
        """Advance the synthetic feed without publishing, useful for deterministic tests."""
        return self._model.next_batch()

    async def publish_step(self) -> MarketDataBatch:
        """Advance one step and publish every generated message to the bus."""
        batch = self.generate_step()
        for fx_rate in batch.fx_rates:
            await self._bus.publish(MARKET_FX, fx_rate)
        for tick in batch.constituent_ticks:
            await self._bus.publish(MARKET_TICKS, tick)
        for tick in batch.etf_ticks:
            await self._bus.publish(MARKET_ETF_TAPE, tick)
        return batch

    async def run(self, *, steps: int | None = None, speed: float = 1.0) -> None:
        """Run the market-data loop until cancelled or until `steps` are published."""
        self._logger.info("marketdata_starting", speed=speed, steps=steps)
        sleep_seconds = 1.0 / (self._settings.market_data.tick_rate_hz * speed)
        completed = 0
        try:
            while steps is None or completed < steps:
                await self.publish_step()
                completed += 1
                await asyncio.sleep(sleep_seconds)
        except asyncio.CancelledError:
            self._logger.info("marketdata_cancelled", completed=completed)
            raise
        finally:
            self._logger.info("marketdata_stopped", completed=completed)
