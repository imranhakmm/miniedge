"""RFQ gateway tests."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from miniedge.bus import AbstractBus
from miniedge.pricing import PricingEngine
from miniedge.refdata import ReferenceData, load_clients, load_instruments
from miniedge.rfq import RFQGateway, create_app
from miniedge.schemas import (
    ClientTier,
    InstrumentKind,
    MarketTick,
    RFQAction,
    RFQDecision,
    RFQRequest,
    RFQStatus,
    Settings,
    Side,
    Trade,
    TradeChannel,
)

TS = datetime(2026, 1, 2, 8, 0, tzinfo=UTC)


class RecordingBus(AbstractBus):
    """Record bus publications for RFQ assertions."""

    def __init__(self) -> None:
        self.published: list[tuple[str, BaseModel]] = []

    async def publish(self, topic: str, message: BaseModel) -> None:
        self.published.append((topic, message))

    def subscribe(self, topic: str, model: type):
        raise NotImplementedError

    async def close(self) -> None:
        return None


def seeded_gateway(project_root, settings: Settings) -> tuple[RFQGateway, RecordingBus, PricingEngine]:
    """Create a gateway with a fully priced MEGA snapshot."""
    instruments = load_instruments(project_root / "config" / "instruments.yaml")
    clients = load_clients(project_root / "config" / "clients.yaml")
    refdata = ReferenceData(instruments, clients)
    bus = RecordingBus()
    pricing = PricingEngine(None, instruments, settings, seed=7)
    mega = next(item for item in instruments.instruments if item.symbol == "MEGA")
    for leg in mega.basket:
        pricing.process_market_tick(
            MarketTick(
                ticker=leg.ticker,
                instrument_kind=InstrumentKind.CONSTITUENT,
                bid=leg.initial_price,
                ask=leg.initial_price,
                currency=leg.currency,
                ts=TS,
                market_factor=0.0,
                correlation_id=f"cid-{leg.ticker}",
            )
        )
    return RFQGateway(bus, pricing, refdata, settings), bus, pricing


def rfq(client_id: str = "CITADEL_AM", *, rfq_id: str = "RFQ-1", quantity: int = 10_000) -> RFQRequest:
    """Create a deterministic RFQ request."""
    return RFQRequest(
        rfq_id=rfq_id,
        client_id=client_id,
        etf="MEGA",
        side=Side.BUY,
        quantity=quantity,
        received_ts=TS,
        correlation_id=f"cid-{rfq_id}",
    )


@pytest.mark.asyncio
async def test_valid_rfq_returns_quote_consistent_with_price_rfq(project_root, settings: Settings) -> None:
    """Valid RFQs return QUOTED and match the pricing engine RFQ function."""
    gateway, _bus, pricing = seeded_gateway(project_root, settings)
    request = rfq()

    response = await gateway.request_quote(request)
    direct = pricing.price_rfq("MEGA", Side.BUY, 10_000, ClientTier.TIER_1)
    assert response.status is RFQStatus.QUOTED
    assert response.quoted_price == pytest.approx(direct.quoted_price)
    assert response.fair_value_at_quote == pytest.approx(direct.fair_value)


@pytest.mark.asyncio
async def test_unknown_and_over_limit_clients_are_rejected(project_root, settings: Settings) -> None:
    """Unknown clients and credit-limit breaches reject before quoting."""
    gateway, _bus, _pricing = seeded_gateway(project_root, settings)

    unknown = await gateway.request_quote(rfq("NO_SUCH_CLIENT", rfq_id="RFQ-BAD"))
    over_limit = await gateway.request_quote(rfq("ORCHARD", rfq_id="RFQ-LIMIT", quantity=500_000))

    assert unknown.status is RFQStatus.REJECTED
    assert unknown.reject_reason == "unknown client"
    assert over_limit.status is RFQStatus.REJECTED
    assert "credit" in (over_limit.reject_reason or "")


@pytest.mark.asyncio
async def test_accept_within_tolerance_emits_rfq_trade(project_root, settings: Settings) -> None:
    """Accepted RFQs emit an RFQ trade with desk side opposite the client."""
    gateway, bus, _pricing = seeded_gateway(project_root, settings)
    request = rfq(rfq_id="RFQ-ACCEPT")
    response = await gateway.request_quote(request)

    outcome = await gateway.decide(
        request.rfq_id,
        RFQDecision(
            rfq_id=request.rfq_id,
            action=RFQAction.ACCEPT,
            decision_ts=TS + timedelta(milliseconds=10),
            correlation_id=request.correlation_id,
        ),
    )
    trades = [message for topic, message in bus.published if isinstance(message, Trade)]

    assert response.status is RFQStatus.QUOTED
    assert outcome.final_status is RFQStatus.ACCEPTED
    assert len(trades) == 1
    trade = trades[0]
    assert trade.channel is TradeChannel.RFQ
    assert trade.side is Side.SELL
    assert trade.counterparty_agent_id == request.client_id
    assert trade.correlation_id == request.correlation_id


@pytest.mark.asyncio
async def test_expired_and_explicit_reject_emit_no_trade(project_root, settings: Settings) -> None:
    """Expired and client-rejected RFQs terminate without trade emission."""
    gateway, bus, _pricing = seeded_gateway(project_root, settings)
    expired = rfq(rfq_id="RFQ-EXPIRED")
    rejected = rfq(rfq_id="RFQ-REJECT")
    await gateway.request_quote(expired)
    await gateway.request_quote(rejected)

    expired_outcome = await gateway.decide(
        expired.rfq_id,
        RFQDecision(
            rfq_id=expired.rfq_id,
            action=RFQAction.ACCEPT,
            decision_ts=TS + timedelta(milliseconds=settings.rfq.validity_ms + 1),
            correlation_id=expired.correlation_id,
        ),
    )
    reject_outcome = await gateway.decide(
        rejected.rfq_id,
        RFQDecision(
            rfq_id=rejected.rfq_id,
            action=RFQAction.REJECT,
            decision_ts=TS + timedelta(milliseconds=10),
            correlation_id=rejected.correlation_id,
        ),
    )

    assert expired_outcome.final_status is RFQStatus.EXPIRED
    assert reject_outcome.final_status is RFQStatus.REJECTED
    assert not [message for _topic, message in bus.published if isinstance(message, Trade)]


@pytest.mark.asyncio
async def test_last_look_rejects_large_fair_value_move(project_root, settings: Settings) -> None:
    """A fair-value move beyond tolerance yields LASTLOOK_REJECT and no trade."""
    gateway, bus, pricing = seeded_gateway(project_root, settings)
    request = rfq(rfq_id="RFQ-LASTLOOK")
    await gateway.request_quote(request)
    instruments = load_instruments(project_root / "config" / "instruments.yaml")
    mega = next(item for item in instruments.instruments if item.symbol == "MEGA")
    leg = mega.basket[0]
    pricing.process_market_tick(
        MarketTick(
            ticker=leg.ticker,
            instrument_kind=InstrumentKind.CONSTITUENT,
            bid=leg.initial_price * 1.2,
            ask=leg.initial_price * 1.2,
            currency=leg.currency,
            ts=TS + timedelta(milliseconds=1),
            market_factor=0.2,
            correlation_id="cid-move",
        )
    )

    outcome = await gateway.decide(
        request.rfq_id,
        RFQDecision(
            rfq_id=request.rfq_id,
            action=RFQAction.ACCEPT,
            decision_ts=TS + timedelta(milliseconds=20),
            correlation_id=request.correlation_id,
        ),
    )

    assert outcome.final_status is RFQStatus.LASTLOOK_REJECT
    assert not [message for _topic, message in bus.published if isinstance(message, Trade)]


@pytest.mark.asyncio
async def test_rfq_determinism(project_root, settings: Settings) -> None:
    """Same seed and scripted decision produce identical RFQ outcome fields."""

    async def run_once() -> tuple[str, float, str]:
        gateway, _bus, _pricing = seeded_gateway(project_root, settings)
        request = rfq(rfq_id="RFQ-DET")
        response = await gateway.request_quote(request)
        outcome = await gateway.decide(
            request.rfq_id,
            RFQDecision(
                rfq_id=request.rfq_id,
                action=RFQAction.ACCEPT,
                decision_ts=TS + timedelta(milliseconds=10),
                correlation_id=request.correlation_id,
            ),
        )
        return outcome.final_status.value, round(response.quoted_price, 8), outcome.trade_id or ""

    assert await run_once() == await run_once()


@pytest.mark.asyncio
async def test_expiry_sweeper_marks_stale_quotes(project_root, settings: Settings) -> None:
    """The lifecycle sweeper expires quoted RFQs with no decision."""
    gateway, bus, _pricing = seeded_gateway(project_root, settings)
    stale = RFQRequest(
        rfq_id="RFQ-SWEEP",
        client_id="CITADEL_AM",
        etf="MEGA",
        side=Side.BUY,
        quantity=10_000,
        received_ts=TS - timedelta(milliseconds=settings.rfq.validity_ms + 100),
        correlation_id="cid-sweep",
    )
    await gateway.request_quote(stale)

    outcomes = await gateway.expire_due_quotes()

    assert outcomes[0].final_status is RFQStatus.EXPIRED
    assert gateway.get(stale.rfq_id).status is RFQStatus.EXPIRED
    assert len(bus.published) == 1


@pytest.mark.asyncio
async def test_gateway_start_stop_runs_sweeper(project_root, settings: Settings) -> None:
    """Gateway startup and shutdown manage the background sweeper cleanly."""
    gateway, _bus, _pricing = seeded_gateway(project_root, settings)

    await gateway.start()
    await asyncio.sleep(0)
    await gateway.stop()


def test_fastapi_routes_health_lookup_fix_and_conflict(project_root, settings: Settings) -> None:
    """The FastAPI app is thin wiring over the gateway class."""
    gateway, _bus, _pricing = seeded_gateway(project_root, settings)
    client = TestClient(create_app(gateway))
    payload = rfq(rfq_id="RFQ-HTTP").model_dump(mode="json")

    assert client.get("/health").json() == {"status": "ok"}
    response = client.post("/rfq", json=payload)
    assert response.status_code == 200
    assert response.json()["status"] == RFQStatus.QUOTED.value
    assert client.get("/rfq/RFQ-HTTP").status_code == 200
    assert "35=R" in client.get("/rfq/RFQ-HTTP/fix").json()["request"]

    decision = RFQDecision(
        rfq_id="RFQ-HTTP",
        action=RFQAction.REJECT,
        decision_ts=TS + timedelta(milliseconds=10),
        correlation_id="cid-RFQ-HTTP",
    ).model_dump(mode="json")
    first_decision = client.post("/rfq/RFQ-HTTP/decision", json=decision)
    second_decision = client.post("/rfq/RFQ-HTTP/decision", json=decision)

    assert first_decision.status_code == 200
    assert first_decision.json()["final_status"] == RFQStatus.REJECTED.value
    assert second_decision.status_code == 409
    assert client.get("/rfq/NOPE").status_code == 404
    assert client.get("/rfq/NOPE/fix").status_code == 404


@pytest.mark.asyncio
async def test_known_client_without_pricing_snapshot_is_rejected(project_root, settings: Settings) -> None:
    """Known clients still reject cleanly if pricing has no fair value yet."""
    instruments = load_instruments(project_root / "config" / "instruments.yaml")
    clients = load_clients(project_root / "config" / "clients.yaml")
    gateway = RFQGateway(
        RecordingBus(),
        PricingEngine(None, instruments, settings, seed=7),
        ReferenceData(instruments, clients),
        settings,
    )

    response = await gateway.request_quote(rfq(rfq_id="RFQ-NOPX"))

    assert response.status is RFQStatus.REJECTED
    assert "fair value" in (response.reject_reason or "")
