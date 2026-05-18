"""Risk service, position keeper, P&L attribution, and feedback-loop tests."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import numpy as np
import pytest

from miniedge.bus import InProcessBus
from miniedge.bus.topics import BOOKING_RESULTS, RISK_INVENTORY
from miniedge.pricing import PricingEngine, SpreadModel
from miniedge.refdata import ReferenceData, load_instruments
from miniedge.risk import PnLAttributor, PositionKeeper, RiskService
from miniedge.schemas import (
    BookingResult,
    BookingStatus,
    InstrumentKind,
    InventoryState,
    MarketTick,
    Settings,
    Side,
    Trade,
    TradeChannel,
)

TS = datetime(2026, 1, 2, 8, 0, tzinfo=UTC)


def trade(
    trade_id: str,
    side: Side,
    quantity: int,
    price: float,
    *,
    fair_value: float | None = None,
    etf: str = "MEGA",
) -> Trade:
    """Build a booked trade from the desk's perspective."""
    return Trade(
        trade_id=trade_id,
        etf=etf,
        side=side,
        quantity=quantity,
        price=price,
        currency="USD",
        channel=TradeChannel.RFQ,
        venue="RFQ",
        counterparty_agent_id="CITADEL_AM",
        fair_value_at_trade=fair_value if fair_value is not None else price,
        ts=TS,
        correlation_id=f"cid-{trade_id}",
    )


def booked(trade_id: str, *, etf: str = "MEGA") -> BookingResult:
    """Create a minimal booked result that Risk can join to its trade cache."""
    return BookingResult(
        trade_id=trade_id,
        etf=etf,
        status=BookingStatus.BOOKED,
        validation_results=(),
        booked_ts=TS,
        correlation_id=f"cid-{trade_id}",
    )


def tick(ticker: str, price: float, currency: str) -> MarketTick:
    """Create a deterministic constituent tick."""
    return MarketTick(
        ticker=ticker,
        instrument_kind=InstrumentKind.CONSTITUENT,
        bid=price,
        ask=price,
        currency=currency,
        ts=TS,
        market_factor=0.0,
        correlation_id=f"cid-{ticker}",
    )


def test_position_keeper_vwap_realised_pnl_and_flip() -> None:
    """VWAP cost, realised P&L, and sign flips follow desk-side quantity."""
    keeper = PositionKeeper()

    state = keeper.apply_trade(trade("B1", Side.BUY, 100, 10.0))
    assert state.net_qty == 100

    state = keeper.apply_trade(trade("B2", Side.BUY, 100, 12.0))
    assert state.net_qty == 200
    assert state.vwap_cost == pytest.approx(11.0)

    state = keeper.apply_trade(trade("S1", Side.SELL, 50, 13.0))
    assert state.net_qty == 150
    assert state.realised_pnl == pytest.approx(100.0)

    state = keeper.apply_trade(trade("S2", Side.SELL, 200, 9.0))
    assert state.net_qty == -50
    assert state.vwap_cost == pytest.approx(9.0)
    assert state.realised_pnl == pytest.approx(-200.0)

    marked = keeper.mark("MEGA", 8.0, TS)
    assert marked.unrealised_pnl == pytest.approx(50.0)


def test_inventory_state_utilisation_is_signed_and_clamped(refdata: ReferenceData, settings: Settings) -> None:
    """Inventory utilisation is net quantity divided by limit, clamped to [-1, 1]."""
    risk = RiskService(None, refdata, settings, seed=7)
    instrument = refdata.get_instrument("MEGA")
    oversized = trade("LONG", Side.BUY, instrument.inventory_limit * 2, 65.0)
    risk.cache_trade(oversized)
    risk.process_booking_result(booked(oversized.trade_id))

    inventory = risk.inventory_state("MEGA", "cid-inv")

    assert inventory.net_qty == instrument.inventory_limit * 2
    assert inventory.limit == instrument.inventory_limit
    assert inventory.utilisation == 1.0


@pytest.mark.asyncio
async def test_risk_publishes_inventory_after_booked_trade(
    refdata: ReferenceData,
    settings: Settings,
) -> None:
    """A booked trade publishes InventoryState on risk.inventory."""
    bus = InProcessBus()
    risk = RiskService(bus, refdata, settings, seed=7)
    inventory_stream = bus.subscribe(RISK_INVENTORY, InventoryState)
    await risk.start()
    await asyncio.sleep(0)
    try:
        booked_trade = trade("PUB", Side.BUY, 10_000, 65.0)
        risk.cache_trade(booked_trade)
        await bus.publish(BOOKING_RESULTS, booked(booked_trade.trade_id))
        inventory = await asyncio.wait_for(anext(inventory_stream), timeout=1.0)
    finally:
        await risk.stop()
        await bus.close()

    assert inventory.etf == "MEGA"
    assert inventory.net_qty == 10_000
    assert inventory.utilisation > 0.0


def test_feedback_loop_shifts_quotes_down_without_widening(
    project_root,
    refdata: ReferenceData,
    settings: Settings,
) -> None:
    """Real Risk inventory feeds Pricing and shifts, rather than widens, quotes."""
    instruments = load_instruments(project_root / "config" / "instruments.yaml")
    pricing = PricingEngine(None, instruments, settings, seed=7)
    risk = RiskService(None, refdata, settings, seed=7)
    mega = next(item for item in instruments.instruments if item.symbol == "MEGA")
    outputs = None
    for leg in mega.basket:
        outputs = pricing.process_market_tick(tick(leg.ticker, leg.initial_price, leg.currency))
    assert outputs is not None
    flat_quote = outputs.quotes[-1]

    long_trade = trade(
        "LOOP",
        Side.BUY,
        mega.inventory_limit // 2,
        flat_quote.fair_value,
        fair_value=flat_quote.fair_value,
    )
    risk.cache_trade(long_trade)
    update = risk.process_booking_result(booked(long_trade.trade_id))
    assert update.inventory is not None
    skewed_quote = pricing.process_inventory(update.inventory).quotes[0]

    assert skewed_quote.inventory_skew > 0.0
    assert skewed_quote.bid < flat_quote.bid
    assert skewed_quote.ask < flat_quote.ask
    assert skewed_quote.half_spread == pytest.approx(flat_quote.half_spread)


def test_loop_regulates_inventory_faster_with_skew(refdata: ReferenceData, settings: Settings) -> None:
    """A seeded skew-aware flow policy mean-reverts inventory faster than flat quotes."""
    instrument = refdata.get_instrument("MEGA")
    model = SpreadModel(settings)

    def run(skew_enabled: bool) -> float:
        rng = np.random.default_rng(42)
        inventory = instrument.inventory_limit
        abs_inventory: list[int] = []
        for _ in range(20):
            net_inventory = inventory if skew_enabled else 0
            spread = model.compute(
                instrument=instrument,
                fair_value=100.0,
                quote_clip_size=10_000,
                ewma_basket_vol=settings.spread.reference_vol,
                net_inventory=net_inventory,
            )
            reversion_qty = int(abs(spread.inventory_skew) / spread.half_spread * 15_000)
            noise = int(rng.integers(-1_000, 1_001))
            if inventory > 0:
                inventory -= reversion_qty
            elif inventory < 0:
                inventory += reversion_qty
            inventory += noise
            abs_inventory.append(abs(inventory))
        return sum(abs_inventory) / len(abs_inventory)

    assert run(skew_enabled=True) < run(skew_enabled=False)


def test_pnl_attribution_signs_and_residual_reconcile() -> None:
    """Spread is positive when earned; adverse selection is negative after markout."""
    pnl = PnLAttributor(markout_horizon_steps=1)
    fill = trade("PNL", Side.SELL, 10, 101.0, fair_value=100.0)

    pnl.record_trade(fill)
    pnl.mark("MEGA", fair_value=102.0)
    breakdown = pnl.breakdown(
        etf="MEGA",
        realised_pnl=0.0,
        unrealised_pnl=-10.0,
        correlation_id="cid-pnl",
    )

    assert breakdown.spread_pnl == pytest.approx(10.0)
    assert breakdown.adverse_selection_pnl == pytest.approx(-20.0)
    assert breakdown.inventory_pnl == pytest.approx(0.0)
    total = (
        breakdown.spread_pnl
        + breakdown.adverse_selection_pnl
        + breakdown.inventory_pnl
        + breakdown.residual_pnl
    )
    assert total == pytest.approx(breakdown.realised_pnl + breakdown.unrealised_pnl)


def test_risk_determinism(refdata: ReferenceData, settings: Settings) -> None:
    """Same booked-trade script yields identical positions and inventory."""

    def run_once() -> tuple[tuple[int, float, float], tuple[int, float]]:
        risk = RiskService(None, refdata, settings, seed=99)
        script = (
            trade("A", Side.BUY, 10_000, 65.0),
            trade("B", Side.SELL, 4_000, 66.0),
        )
        latest = None
        for item in script:
            risk.cache_trade(item)
            latest = risk.process_booking_result(booked(item.trade_id))
        assert latest is not None
        assert latest.position is not None
        assert latest.inventory is not None
        position = latest.position
        inventory = latest.inventory
        return (
            (position.net_qty, position.vwap_cost, position.realised_pnl),
            (inventory.net_qty, inventory.utilisation),
        )

    assert run_once() == run_once()
