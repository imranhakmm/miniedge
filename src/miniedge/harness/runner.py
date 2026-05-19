"""Full in-process scenario harness and deterministic replay."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from miniedge.amm import AMMQuotingService, VenueSimulator
from miniedge.analytics import build_eod_report, load_event_log
from miniedge.booking import BookingService, BookingStore
from miniedge.bus import InProcessBus
from miniedge.bus.topics import (
    BOOKING_RESULTS,
    HEDGE_INSTRUCTIONS,
    MARKET_ETF_TAPE,
    MARKET_FX,
    MARKET_TICKS,
    PRICING_CREATE_REDEEM,
    PRICING_INAV,
    PRICING_QUOTES,
    RFQ_OUTCOMES,
    RISK_DESK,
    RISK_INVENTORY,
    RISK_PNL,
    RISK_POSITIONS,
    TRADES,
    VENUE_BOOK,
    VENUE_ORDERS,
)
from miniedge.clientsim import ClientSimulator
from miniedge.harness.scenarios import get_scenario
from miniedge.marketdata import SyntheticMarketModel
from miniedge.pricing import PricingEngine
from miniedge.refdata import ReferenceData, load_clients, load_instruments, load_settings
from miniedge.rfq import RFQGateway
from miniedge.risk import RiskService
from miniedge.schemas import (
    BookingResult,
    BookSnapshot,
    CreationRedemptionSignal,
    DeskRiskSnapshot,
    EODReport,
    HedgeInstruction,
    INAVSnapshot,
    InstrumentKind,
    InventoryState,
    MarketTick,
    Order,
    OrderType,
    PnLBreakdown,
    Position,
    Quote,
    RFQAction,
    RFQDecision,
    RFQOutcome,
    RFQRequest,
    RFQResponse,
    Side,
    TimeInForce,
    Trade,
    TradeChannel,
)
from miniedge.schemas.config import InstrumentConfig, InstrumentUniverse

PROJECT_ROOT = Path(__file__).resolve().parents[3]
RUNS_DIR = PROJECT_ROOT / "data" / "runs"
RUN_TS = datetime(2026, 1, 2, 8, 0, tzinfo=UTC)


@dataclass(frozen=True)
class ScenarioRunResult:
    """Artifacts produced by a completed scenario run."""

    report: EODReport
    events: list[dict[str, Any]]
    output_dir: Path


async def run_scenario(
    name: str,
    *,
    seed: int,
    minutes: int,
    speed: float,
    output_root: Path | None = None,
) -> ScenarioRunResult:
    """Run the full MiniEdge platform in-process under a named scenario."""
    scenario = get_scenario(name)
    output_dir = _output_dir(output_root, scenario.name, seed, minutes)
    if output_dir.exists():
        _clear_run_dir(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    instruments = load_instruments(PROJECT_ROOT / "config" / "instruments.yaml")
    clients = load_clients(PROJECT_ROOT / "config" / "clients.yaml")
    base_settings = load_settings(PROJECT_ROOT / "config" / "settings.yaml")
    settings = scenario.apply(base_settings)
    refdata = ReferenceData(instruments, clients)
    events: list[dict[str, Any]] = [
        {
            "type": "scenario_metadata",
            "ts": RUN_TS.isoformat(),
            "payload": {
                "scenario": scenario.name,
                "seed": seed,
                "minutes": minutes,
                "speed": speed,
                "run_id": _run_id(scenario.name, seed, minutes),
                "hypothesis": scenario.hypothesis,
            },
        }
    ]
    bus = InProcessBus()
    pricing = PricingEngine(bus, instruments, settings, seed=seed)
    venue = VenueSimulator(bus, instruments, settings)
    amm = AMMQuotingService(bus, settings)
    booking = BookingService(bus, refdata, settings, BookingStore(str(output_dir / "booking.sqlite")))
    risk = RiskService(bus, refdata, settings, seed=seed)
    gateway = RFQGateway(bus, pricing, refdata, settings)
    clientsim = ClientSimulator(refdata, settings, seed=seed)
    steps = _steps_for(minutes)
    model = SyntheticMarketModel(instruments, settings, seed=seed, start_ts=RUN_TS)
    batches = [model.next_batch() for _ in range(steps + settings.amm.informed_lookahead_steps + 1)]
    market_factors = tuple(batch.market_factor for batch in batches)
    monitor_tasks = _start_monitors(bus, events)

    await pricing.start()
    await venue.start()
    await amm.start()
    await booking.start()
    await risk.start()
    await gateway.start()
    await asyncio.sleep(0)
    try:
        first_batch = batches[0]
        await _publish_market_batch(bus, events, first_batch)
        await asyncio.sleep(0.05)
        first_quote = await _wait_for_quote(pricing, "MEGA")
        await _forced_rfq(
            gateway=gateway,
            refdata=refdata,
            events=events,
            etf="MEGA",
            client_side=Side.BUY,
            quantity=50_000,
            ts=first_quote.ts,
            rfq_id="HARNESS-RFQ-BOOTSTRAP",
        )
        await _forced_amm_fill(bus, first_quote)
        await _bad_validation_trade(bus, first_quote)
        if scenario.dislocation:
            await _force_dislocation(bus, events, pricing, instruments, first_quote.ts)

        for step, batch in enumerate(batches[1:steps], start=1):
            await _publish_market_batch(bus, events, batch)
            simulated = await clientsim.run_rfq_step(gateway, ts=batch.ts)
            if simulated is not None:
                _record_rfq_response(events, simulated.response, refdata)
            if (
                scenario.forced_client_side is not None
                and scenario.forced_rfq_every_steps > 0
                and step % scenario.forced_rfq_every_steps == 0
            ):
                await _forced_rfq(
                    gateway=gateway,
                    refdata=refdata,
                    events=events,
                    etf="MEGA",
                    client_side=scenario.forced_client_side,
                    quantity=scenario.forced_rfq_quantity,
                    ts=batch.ts,
                    rfq_id=f"HARNESS-RFQ-{scenario.name}-{step:04d}",
                )
            for decision in clientsim.generate_venue_flow(
                step=step,
                quotes=pricing.latest_quotes,
                market_factors=market_factors,
                ts=batch.ts,
            ):
                await bus.publish(VENUE_ORDERS, decision.order)
            await asyncio.sleep(max(0.001, 1.0 / (settings.market_data.tick_rate_hz * speed)))
        await asyncio.sleep(0.1)
    finally:
        await gateway.stop()
        await risk.stop()
        await booking.stop()
        await amm.stop()
        await venue.stop()
        await pricing.stop()
        for task in monitor_tasks:
            task.cancel()
        for task in monitor_tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
        await bus.close()

    report = build_eod_report(
        events=events,
        scenario=scenario.name,
        seed=seed,
        minutes=minutes,
        speed=speed,
        run_id=_run_id(scenario.name, seed, minutes),
        hypothesis=scenario.hypothesis,
        output_dir=output_dir,
    )
    _write_edge_state(output_dir, events, report)
    return ScenarioRunResult(report=report, events=events, output_dir=output_dir)


def replay_scenario(event_log_path: str | Path) -> EODReport:
    """Replay a saved event log into the same deterministic EOD report."""
    path = Path(event_log_path)
    events = load_event_log(path)
    metadata = _metadata(events)
    scenario = get_scenario(str(metadata["scenario"]))
    report = build_eod_report(
        events=events,
        scenario=scenario.name,
        seed=int(metadata["seed"]),
        minutes=int(metadata["minutes"]),
        speed=float(metadata["speed"]),
        run_id=str(metadata["run_id"]),
        hypothesis=str(metadata["hypothesis"]),
        output_dir=path.parent,
    )
    _write_edge_state(path.parent, events, report)
    return report


def run_scenario_sync(
    name: str,
    *,
    seed: int,
    minutes: int,
    speed: float,
    output_root: Path | None = None,
) -> ScenarioRunResult:
    """Synchronous wrapper used by scripts and tests."""
    return asyncio.run(
        run_scenario(
            name,
            seed=seed,
            minutes=minutes,
            speed=speed,
            output_root=output_root,
        )
    )


def latest_run_dir(root: Path | None = None) -> Path | None:
    """Return the most recently modified scenario run directory."""
    runs_root = RUNS_DIR if root is None else root
    if not runs_root.exists():
        return None
    candidates = [path for path in runs_root.iterdir() if path.is_dir()]
    if not candidates:
        return None
    return max(candidates, key=lambda path: path.stat().st_mtime)


def _start_monitors(bus: InProcessBus, events: list[dict[str, Any]]) -> tuple[asyncio.Task[None], ...]:
    return (
        asyncio.create_task(_monitor(bus, PRICING_QUOTES, Quote, "quote", events)),
        asyncio.create_task(_monitor(bus, PRICING_INAV, INAVSnapshot, "inav", events)),
        asyncio.create_task(
            _monitor(bus, PRICING_CREATE_REDEEM, CreationRedemptionSignal, "create_redeem_signal", events)
        ),
        asyncio.create_task(_monitor(bus, VENUE_BOOK, BookSnapshot, "book", events)),
        asyncio.create_task(_monitor(bus, TRADES, Trade, "trade", events)),
        asyncio.create_task(_monitor(bus, BOOKING_RESULTS, BookingResult, "booking_result", events)),
        asyncio.create_task(_monitor(bus, HEDGE_INSTRUCTIONS, HedgeInstruction, "hedge", events)),
        asyncio.create_task(_monitor(bus, RFQ_OUTCOMES, RFQOutcome, "rfq_outcome", events)),
        asyncio.create_task(_monitor(bus, RISK_POSITIONS, Position, "position", events)),
        asyncio.create_task(_monitor(bus, RISK_INVENTORY, InventoryState, "inventory", events)),
        asyncio.create_task(_monitor(bus, RISK_PNL, PnLBreakdown, "pnl", events)),
        asyncio.create_task(_monitor(bus, RISK_DESK, DeskRiskSnapshot, "desk", events)),
    )


async def _monitor(
    bus: InProcessBus,
    topic: str,
    model: type[BaseModel],
    event_type: str,
    events: list[dict[str, Any]],
) -> None:
    async for message in bus.subscribe(topic, model):
        events.append(_event(event_type, message))


async def _publish_market_batch(bus: InProcessBus, events: list[dict[str, Any]], batch: Any) -> None:
    for fx_rate in batch.fx_rates:
        events.append(_event("fx", fx_rate))
        await bus.publish(MARKET_FX, fx_rate)
    for tick in batch.constituent_ticks:
        events.append(_event("market_tick", tick))
        await bus.publish(MARKET_TICKS, tick)
    for tick in batch.etf_ticks:
        events.append(_event("etf_tape", tick))
        await bus.publish(MARKET_ETF_TAPE, tick)


async def _forced_rfq(
    *,
    gateway: RFQGateway,
    refdata: ReferenceData,
    events: list[dict[str, Any]],
    etf: str,
    client_side: Side,
    quantity: int,
    ts: datetime,
    rfq_id: str,
) -> None:
    request = RFQRequest(
        rfq_id=rfq_id,
        client_id="CITADEL_AM",
        etf=etf,
        side=client_side,
        quantity=quantity,
        received_ts=ts,
        correlation_id=f"cid-{rfq_id}",
    )
    response = await gateway.request_quote(request)
    _record_rfq_response(events, response, refdata)
    if response.status.value != "QUOTED":
        return
    decision = RFQDecision(
        rfq_id=rfq_id,
        action=RFQAction.ACCEPT,
        decision_ts=ts + timedelta(milliseconds=10),
        correlation_id=request.correlation_id,
    )
    await gateway.decide(rfq_id, decision)
    await asyncio.sleep(0.03)


async def _forced_amm_fill(bus: InProcessBus, quote: Quote) -> None:
    order = Order(
        client_order_id="HARNESS-MKT-BUY-0001",
        etf=quote.etf,
        side=Side.BUY,
        price=None,
        quantity=min(1_000, quote.ask_size),
        order_type=OrderType.MARKET,
        tif=TimeInForce.IOC,
        agent_id="HARNESS_NOISE",
        is_desk=False,
        ts=quote.ts,
        correlation_id="cid-harness-amm-fill",
    )
    await bus.publish(VENUE_ORDERS, order)
    await asyncio.sleep(0.05)


async def _bad_validation_trade(bus: InProcessBus, quote: Quote) -> None:
    trade = Trade(
        trade_id="HARNESS-BAD-QTY",
        etf=quote.etf,
        side=Side.SELL,
        quantity=0,
        price=quote.fair_value,
        currency="USD",
        channel=TradeChannel.RFQ,
        venue="RFQ",
        counterparty_agent_id="CITADEL_AM",
        quote_id=quote.quote_id,
        fair_value_at_trade=quote.fair_value,
        ts=quote.ts,
        correlation_id="cid-harness-bad-qty",
    )
    await bus.publish(TRADES, trade)
    await asyncio.sleep(0.03)


async def _force_dislocation(
    bus: InProcessBus,
    events: list[dict[str, Any]],
    pricing: PricingEngine,
    instruments: InstrumentUniverse,
    ts: datetime,
) -> None:
    for instrument in instruments.instruments:
        inav = pricing.latest_inavs.get(instrument.symbol)
        if inav is None:
            continue
        premium = (instrument.ap_creation_fee_bps + 20.0) / 10_000.0
        tape = MarketTick(
            ticker=instrument.symbol,
            instrument_kind=InstrumentKind.ETF,
            bid=inav.inav * (1.0 + premium),
            ask=inav.inav * (1.0 + premium),
            currency=instrument.listing_currency,
            ts=ts + timedelta(seconds=5),
            market_factor=0.0,
            correlation_id=f"cid-dislocation-{instrument.symbol}",
        )
        events.append(_event("etf_tape", tape))
        await bus.publish(MARKET_ETF_TAPE, tape)
    mega = _instrument(instruments, "MEGA")
    leg = mega.basket[0]
    gap = MarketTick(
        ticker=leg.ticker,
        instrument_kind=InstrumentKind.CONSTITUENT,
        bid=leg.initial_price * 0.94,
        ask=leg.initial_price * 0.94,
        currency=leg.currency,
        ts=ts + timedelta(seconds=8),
        market_factor=-0.02,
        correlation_id="cid-dislocation-gap",
    )
    events.append(_event("market_tick", gap))
    await bus.publish(MARKET_TICKS, gap)
    await asyncio.sleep(0.05)


async def _wait_for_quote(pricing: PricingEngine, etf: str) -> Quote:
    for _ in range(100):
        quote = pricing.latest_quotes.get(etf)
        if quote is not None:
            return quote
        await asyncio.sleep(0.01)
    raise RuntimeError(f"timed out waiting for quote: {etf}")


def _record_rfq_response(
    events: list[dict[str, Any]],
    response: RFQResponse,
    refdata: ReferenceData,
) -> None:
    payload = response.model_dump(mode="json")
    if response.client_id is not None:
        payload["client_tier"] = refdata.get_client(response.client_id).tier.value
    events.append({"type": "rfq_response", "ts": response.quoted_at.isoformat(), "payload": payload})


def _event(event_type: str, message: BaseModel) -> dict[str, Any]:
    payload = message.model_dump(mode="json")
    ts = payload.get("ts") or payload.get("booked_ts") or payload.get("quoted_at") or payload.get("created_at")
    return {"type": event_type, "ts": str(ts), "payload": payload}


def _write_edge_state(output_dir: Path, events: list[dict[str, Any]], report: EODReport) -> None:
    state = {
        "report": report.model_dump(mode="json"),
        "quotes": _latest_by_key(events, "quote", "etf"),
        "inavs": _latest_by_key(events, "inav", "etf"),
        "books": _latest_by_key(events, "book", "etf"),
        "positions": _latest_by_key(events, "position", "etf"),
        "inventories": _latest_by_key(events, "inventory", "etf"),
        "pnl": _latest_by_key(events, "pnl", "etf"),
        "desk": _latest_payload(events, "desk"),
        "signals": [_payload(event) for event in events if event["type"] == "create_redeem_signal"],
        "trades": [_payload(event) for event in events if event["type"] == "trade"],
        "bookings": [_payload(event) for event in events if event["type"] == "booking_result"],
        "rfq_responses": [_payload(event) for event in events if event["type"] == "rfq_response"],
        "rfq_outcomes": [_payload(event) for event in events if event["type"] == "rfq_outcome"],
    }
    (output_dir / "edge_state.json").write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")


def _latest_by_key(events: list[dict[str, Any]], event_type: str, key: str) -> list[dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for event in events:
        if event["type"] != event_type:
            continue
        payload = _payload(event)
        latest[str(payload[key])] = payload
    return [latest[item] for item in sorted(latest)]


def _latest_payload(events: list[dict[str, Any]], event_type: str) -> dict[str, Any] | None:
    for event in reversed(events):
        if event["type"] == event_type:
            return _payload(event)
    return None


def _payload(event: dict[str, Any]) -> dict[str, Any]:
    payload = event.get("payload", {})
    if isinstance(payload, dict):
        return payload
    return {}


def _metadata(events: list[dict[str, Any]]) -> dict[str, Any]:
    for event in events:
        if event["type"] == "scenario_metadata":
            return _payload(event)
    raise ValueError("event log missing scenario_metadata")


def _instrument(instruments: InstrumentUniverse, symbol: str) -> InstrumentConfig:
    return next(instrument for instrument in instruments.instruments if instrument.symbol == symbol)


def _steps_for(minutes: int) -> int:
    return max(16, min(80, minutes * 12))


def _run_id(scenario: str, seed: int, minutes: int) -> str:
    return f"{scenario}_seed{seed}_m{minutes}"


def _output_dir(root: Path | None, scenario: str, seed: int, minutes: int) -> Path:
    base = RUNS_DIR if root is None else root
    return base / _run_id(scenario, seed, minutes)


def _clear_run_dir(path: Path) -> None:
    for child in path.iterdir():
        if child.is_file():
            child.unlink()
