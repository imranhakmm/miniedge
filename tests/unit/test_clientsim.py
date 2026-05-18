"""Client simulator RFQ acceptance and determinism tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from miniedge.clientsim import ClientSimulator
from miniedge.refdata import ReferenceData
from miniedge.schemas import ClientTier, RFQResponse, RFQStatus, Settings, Side

TS = datetime(2026, 1, 2, 8, 0, tzinfo=UTC)


def response(price: float, *, rfq_id: str) -> RFQResponse:
    """Create a quoted RFQ response with fair value fixed at 100."""
    return RFQResponse(
        rfq_id=rfq_id,
        client_id="CITADEL_AM",
        etf="MEGA",
        side=Side.BUY,
        quantity=10_000,
        quoted_price=price,
        fair_value_at_quote=100.0,
        status=RFQStatus.QUOTED,
        valid_until_ts=TS + timedelta(milliseconds=500),
        quote_id=f"Q-{rfq_id}",
        quoted_at=TS,
        correlation_id=f"cid-{rfq_id}",
    )


def test_client_accepts_tighter_quotes_more_often(
    refdata: ReferenceData,
    settings: Settings,
) -> None:
    """The seeded acceptance policy wins more flow for tighter quotes."""
    tight = response(100.02, rfq_id="TIGHT")
    wide = response(100.50, rfq_id="WIDE")
    tight_sim = ClientSimulator(refdata, settings, seed=7)
    wide_sim = ClientSimulator(refdata, settings, seed=7)

    assert tight_sim.acceptance_probability(tight, ClientTier.TIER_1) > wide_sim.acceptance_probability(
        wide,
        ClientTier.TIER_1,
    )
    assert tight_sim.accept_batch(tight, ClientTier.TIER_1, trials=1_000) > wide_sim.accept_batch(
        wide,
        ClientTier.TIER_1,
        trials=1_000,
    )


def test_client_simulator_is_deterministic(refdata: ReferenceData, settings: Settings) -> None:
    """Same seed produces identical RFQ requests and accept/reject draws."""
    first = ClientSimulator(refdata, settings, seed=19)
    second = ClientSimulator(refdata, settings, seed=19)
    tight = response(100.02, rfq_id="DET")

    request_a = first.next_rfq_request(ts=TS)
    request_b = second.next_rfq_request(ts=TS)
    accepts_a = first.accept_batch(tight, ClientTier.TIER_2, trials=100)
    accepts_b = second.accept_batch(tight, ClientTier.TIER_2, trials=100)

    assert request_a.model_dump(mode="json", exclude={"created_at"}) == request_b.model_dump(
        mode="json",
        exclude={"created_at"},
    )
    assert accepts_a == accepts_b
