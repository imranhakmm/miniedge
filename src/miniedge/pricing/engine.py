"""Pricing engine converting market data into iNAVs, quotes, and RFQ prices."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta

from miniedge.bus import AbstractBus
from miniedge.bus.topics import (
    MARKET_ETF_TAPE,
    MARKET_FX,
    MARKET_TICKS,
    PRICING_CREATE_REDEEM,
    PRICING_INAV,
    PRICING_QUOTES,
    RISK_INVENTORY,
)
from miniedge.common.logging import get_logger
from miniedge.pricing.fair_value import FairValueModel
from miniedge.pricing.inav import INAVCalculation, INAVCalculator
from miniedge.pricing.signals import compute_creation_redemption_signal
from miniedge.pricing.spread import EWMABasketVolatility, SpreadModel
from miniedge.schemas import (
    ClientTier,
    CreationRedemptionSignal,
    FxRate,
    INAVSnapshot,
    InstrumentKind,
    InventoryState,
    MarketTick,
    Quote,
    RFQPriceResult,
    Settings,
    Side,
    SpreadBreakdown,
)
from miniedge.schemas.config import InstrumentConfig, InstrumentUniverse


@dataclass(frozen=True)
class PricingOutputs:
    """Synchronous outputs produced by one pricing-engine input event."""

    inav_snapshots: tuple[INAVSnapshot, ...] = ()
    quotes: tuple[Quote, ...] = ()
    signals: tuple[CreationRedemptionSignal, ...] = ()


@dataclass(frozen=True)
class QuoteContext:
    """Internal state needed to price RFQs off the latest quote snapshot."""

    fair_value: float
    vol_multiplier: float
    inventory_skew: float
    ts: datetime


class PricingEngine:
    """Consumes ticks, FX, tape, and inventory to produce ETF pricing outputs."""

    def __init__(
        self,
        bus: AbstractBus | None,
        instruments: InstrumentUniverse,
        settings: Settings,
        *,
        seed: int,
    ) -> None:
        self._bus = bus
        self._settings = settings
        self._instruments = {instrument.symbol: instrument for instrument in instruments.instruments}
        self._calculator = INAVCalculator(instruments, settings, seed)
        self._fair_value_model = FairValueModel(settings)
        self._volatility = EWMABasketVolatility(settings.spread.ewma_lambda)
        self._spread_model = SpreadModel(settings)
        self._latest_inav: dict[str, INAVSnapshot] = {}
        self._latest_quote_context: dict[str, QuoteContext] = {}
        self._latest_quotes: dict[str, Quote] = {}
        self._latest_signals: dict[str, CreationRedemptionSignal] = {}
        self._latest_tape: dict[str, MarketTick] = {}
        self._inventory: dict[str, InventoryState] = {}
        self._quote_sequence = 0
        self._tasks: list[asyncio.Task[None]] = []
        self._logger = get_logger("miniedge.pricing", service="pricing")

    @property
    def latest_quotes(self) -> dict[str, Quote]:
        """Return a copy of the latest quote per ETF for demo inspection."""
        return dict(self._latest_quotes)

    @property
    def latest_inavs(self) -> dict[str, INAVSnapshot]:
        """Return a copy of the latest iNAV per ETF for demo inspection."""
        return dict(self._latest_inav)

    def fair_value(self, etf: str) -> float:
        """Return the latest fair value used for quotes and RFQ last-look."""
        context = self._latest_quote_context.get(etf)
        if context is None:
            raise KeyError(f"no fair value available: {etf}")
        return context.fair_value

    @property
    def latest_signals(self) -> dict[str, CreationRedemptionSignal]:
        """Return a copy of the latest create/redeem signal per ETF."""
        return dict(self._latest_signals)

    def process_market_tick(self, tick: MarketTick) -> PricingOutputs:
        """Process a constituent or ETF tape tick synchronously."""
        if tick.instrument_kind is InstrumentKind.ETF:
            return self._process_etf_tape(tick)
        calculations = self._calculator.process_tick(tick)
        return self._process_calculations(calculations)

    def process_fx(self, fx_rate: FxRate) -> PricingOutputs:
        """Process an FX update synchronously."""
        calculations = self._calculator.process_fx(fx_rate)
        return self._process_calculations(calculations)

    def process_inventory(self, inventory: InventoryState) -> PricingOutputs:
        """Update inventory state and refresh the ETF quote if iNAV is known."""
        self._inventory[inventory.etf] = inventory
        snapshot = self._latest_inav.get(inventory.etf)
        if snapshot is None:
            return PricingOutputs()
        calculation = INAVCalculation(
            snapshot=snapshot,
            aggregate_beta=1.0,
            latest_market_factor=None,
        )
        quote = self._quote_from_calculation(calculation)
        return PricingOutputs(quotes=(quote,))

    def price_rfq(
        self,
        etf: str,
        side: Side,
        quantity: int,
        client_tier: ClientTier,
    ) -> RFQPriceResult:
        """Return a synchronous RFQ price from the latest fair-value snapshot."""
        instrument = self._instrument(etf)
        context = self._latest_quote_context.get(etf)
        if context is None:
            raise KeyError(f"no fair value available for RFQ pricing: {etf}")
        size_impact = self._settings.rfq.size_impact_alpha * (
            quantity / instrument.adv_shares
        ) ** self._settings.rfq.size_impact_gamma
        base_bps = self._settings.rfq.base_rfq_half_spread_bps[instrument.liquidity_tier]
        client_multiplier = self._settings.rfq.client_tier_multipliers[client_tier]
        half_spread = (
            context.fair_value
            * base_bps
            / 10_000.0
            * context.vol_multiplier
            * client_multiplier
            * (1.0 + size_impact)
        )
        if side is Side.BUY:
            quoted_price = context.fair_value + half_spread - context.inventory_skew
        else:
            quoted_price = context.fair_value - half_spread - context.inventory_skew
        quote_id = self._next_quote_id(etf, prefix="RFQ")
        return RFQPriceResult(
            etf=etf,
            side=side,
            quantity=quantity,
            quoted_price=quoted_price,
            fair_value=context.fair_value,
            half_spread=half_spread,
            size_impact_component=context.fair_value
            * base_bps
            / 10_000.0
            * context.vol_multiplier
            * client_multiplier
            * size_impact,
            client_tier=client_tier,
            quote_id=quote_id,
            validity_ms=self._settings.rfq.validity_ms,
            ts=context.ts,
            correlation_id=f"cid-{quote_id}",
        )

    async def start(self) -> None:
        """Start bus subscriptions for market data and inventory."""
        if self._bus is None:
            raise RuntimeError("pricing engine has no bus")
        self._logger.info("pricing_starting")
        self._tasks = [
            asyncio.create_task(self._consume_ticks()),
            asyncio.create_task(self._consume_fx()),
            asyncio.create_task(self._consume_etf_tape()),
            asyncio.create_task(self._consume_inventory()),
        ]

    async def stop(self) -> None:
        """Cancel bus consumers during graceful shutdown."""
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            try:
                await task
            except asyncio.CancelledError:
                continue
        self._tasks.clear()
        self._logger.info("pricing_stopped")

    async def publish_outputs(self, outputs: PricingOutputs) -> None:
        """Publish synchronous pricing outputs to the bus."""
        if self._bus is None:
            return
        for snapshot in outputs.inav_snapshots:
            await self._bus.publish(PRICING_INAV, snapshot)
        for quote in outputs.quotes:
            await self._bus.publish(PRICING_QUOTES, quote)
        for signal in outputs.signals:
            await self._bus.publish(PRICING_CREATE_REDEEM, signal)

    async def _consume_ticks(self) -> None:
        assert self._bus is not None
        async for tick in self._bus.subscribe(MARKET_TICKS, MarketTick):
            await self.publish_outputs(self.process_market_tick(tick))

    async def _consume_fx(self) -> None:
        assert self._bus is not None
        async for fx_rate in self._bus.subscribe(MARKET_FX, FxRate):
            await self.publish_outputs(self.process_fx(fx_rate))

    async def _consume_etf_tape(self) -> None:
        assert self._bus is not None
        async for tick in self._bus.subscribe(MARKET_ETF_TAPE, MarketTick):
            await self.publish_outputs(self.process_market_tick(tick))

    async def _consume_inventory(self) -> None:
        assert self._bus is not None
        async for inventory in self._bus.subscribe(RISK_INVENTORY, InventoryState):
            await self.publish_outputs(self.process_inventory(inventory))

    def _process_calculations(self, calculations: tuple[INAVCalculation, ...]) -> PricingOutputs:
        snapshots: list[INAVSnapshot] = []
        quotes: list[Quote] = []
        signals: list[CreationRedemptionSignal] = []
        for calculation in calculations:
            snapshot = calculation.snapshot
            self._latest_inav[snapshot.etf] = snapshot
            snapshots.append(snapshot)
            if not snapshot.is_complete:
                continue
            quote = self._quote_from_calculation(calculation)
            quotes.append(quote)
            tape_tick = self._latest_tape.get(snapshot.etf)
            if tape_tick is not None:
                signal = self._signal_from_tape(snapshot, tape_tick)
                self._latest_signals[snapshot.etf] = signal
                signals.append(signal)
        return PricingOutputs(
            inav_snapshots=tuple(snapshots),
            quotes=tuple(quotes),
            signals=tuple(signals),
        )

    def _process_etf_tape(self, tick: MarketTick) -> PricingOutputs:
        self._latest_tape[tick.ticker] = tick
        snapshot = self._latest_inav.get(tick.ticker)
        if snapshot is None:
            return PricingOutputs()
        signal = self._signal_from_tape(snapshot, tick)
        self._latest_signals[tick.ticker] = signal
        return PricingOutputs(signals=(signal,))

    def _quote_from_calculation(self, calculation: INAVCalculation) -> Quote:
        snapshot = calculation.snapshot
        instrument = self._instrument(snapshot.etf)
        fair_value, _drift_adjustment = self._fair_value_model.compute(
            etf=snapshot.etf,
            inav=snapshot.inav,
            is_complete=snapshot.is_complete,
            aggregate_beta=calculation.aggregate_beta,
            latest_market_factor=calculation.latest_market_factor,
        )
        ewma_vol = self._volatility.update(snapshot.etf, snapshot.inav)
        inventory = self._inventory.get(
            snapshot.etf,
            InventoryState(etf=snapshot.etf, limit=instrument.inventory_limit, correlation_id=snapshot.correlation_id),
        )
        spread = self._spread_model.compute(
            instrument=instrument,
            fair_value=fair_value,
            quote_clip_size=self._settings.spread.default_quote_size,
            ewma_basket_vol=ewma_vol,
            net_inventory=inventory.net_qty,
        )
        bid = fair_value - spread.half_spread - spread.inventory_skew
        ask = fair_value + spread.half_spread - spread.inventory_skew
        assert bid < fair_value < ask
        assert bid < ask
        quote_id = self._next_quote_id(snapshot.etf)
        valid_until = snapshot.ts + timedelta(milliseconds=self._settings.spread.quote_validity_ms)
        spread_breakdown = SpreadBreakdown(
            etf=snapshot.etf,
            base_spread_bps=self._settings.spread.base_spread_bps[instrument.liquidity_tier],
            volatility_multiplier=spread.volatility_multiplier,
            size_factor=spread.size_factor,
            half_spread=spread.half_spread,
            inventory_skew=spread.inventory_skew,
            base_spread_component=spread.base_spread_component,
            vol_component=spread.vol_component,
            size_component=spread.size_component,
            correlation_id=snapshot.correlation_id,
        )
        quote = Quote(
            quote_id=quote_id,
            etf=snapshot.etf,
            bid=bid,
            ask=ask,
            bid_size=self._settings.spread.default_quote_size,
            ask_size=self._settings.spread.default_quote_size,
            fair_value=fair_value,
            inav=snapshot.inav,
            premium_discount=0.0,
            staleness_ms=snapshot.staleness_ms,
            half_spread=spread.half_spread,
            base_spread_component=spread.base_spread_component,
            vol_component=spread.vol_component,
            size_component=spread.size_component,
            inventory_skew=spread.inventory_skew,
            spread=spread_breakdown,
            valid_until=valid_until,
            validity_ms=self._settings.spread.quote_validity_ms,
            ts=snapshot.ts,
            correlation_id=snapshot.correlation_id,
            latency=snapshot.latency,
        )
        self._latest_quotes[snapshot.etf] = quote
        self._latest_quote_context[snapshot.etf] = QuoteContext(
            fair_value=fair_value,
            vol_multiplier=spread.volatility_multiplier,
            inventory_skew=spread.inventory_skew,
            ts=snapshot.ts,
        )
        return quote

    def _signal_from_tape(
        self, snapshot: INAVSnapshot, tape_tick: MarketTick
    ) -> CreationRedemptionSignal:
        return compute_creation_redemption_signal(
            instrument=self._instrument(snapshot.etf),
            inav=snapshot.inav,
            tape_mid=tape_tick.mid,
            settings=self._settings,
            ts=tape_tick.ts,
            correlation_id=tape_tick.correlation_id,
            latency=tape_tick.latency,
        )

    def _instrument(self, etf: str) -> InstrumentConfig:
        try:
            return self._instruments[etf]
        except KeyError as exc:
            raise KeyError(f"unknown ETF: {etf}") from exc

    def _next_quote_id(self, etf: str, *, prefix: str = "Q") -> str:
        self._quote_sequence += 1
        return f"{prefix}-{etf}-{self._quote_sequence:08d}"
