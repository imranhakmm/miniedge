"""Foundation schema tests."""

from datetime import timedelta

import pytest
from pydantic import ValidationError

from miniedge.common.latency import mark_processed, stamp_emitted
from miniedge.common.time import utc_now
from miniedge.schemas import (
    MarketTick,
    Quote,
    RFQRequest,
    RFQResponse,
    RFQStatus,
    Side,
    SpreadBreakdown,
)


def test_market_tick_mid_and_crossed_market_validation() -> None:
    """Market ticks expose a mid and reject crossed quotes before valuation."""
    tick = MarketTick(ticker="ABC", bid=99.9, ask=100.1, currency="USD")

    assert tick.mid == pytest.approx(100.0)

    with pytest.raises(ValidationError, match="ask must be greater"):
        MarketTick(ticker="ABC", bid=100.2, ask=100.1, currency="USD")


def test_rfq_fix_lite_round_trip_fields() -> None:
    """RFQ schemas render the important trading fields as FIX-style tags."""
    request = RFQRequest(
        rfq_id="RFQ-1",
        client_id="CLIENT_A",
        etf="MEGA",
        side=Side.BUY,
        quantity=200_000,
        correlation_id="cid-test",
    )
    response = RFQResponse(
        rfq_id=request.rfq_id,
        client_id=request.client_id,
        etf=request.etf,
        side=request.side,
        quantity=request.quantity,
        quoted_price=50.25,
        fair_value=50.2,
        status=RFQStatus.QUOTED,
        valid_until=utc_now() + timedelta(seconds=3),
        correlation_id=request.correlation_id,
    )

    assert "35=R" in request.to_fix_lite()
    assert "131=RFQ-1" in request.to_fix_lite()
    assert "54=1" in request.to_fix_lite()
    assert "35=S" in response.to_fix_lite()
    assert "44=50.250000" in response.to_fix_lite()
    assert "112=cid-test" in response.to_fix_lite()


def test_quote_rejects_inverted_market() -> None:
    """Quote schema prevents an inverted streamed market."""
    spread = SpreadBreakdown(
        etf="MEGA",
        base_spread_bps=1.5,
        volatility_multiplier=1.0,
        size_factor=0.0,
        half_spread=0.01,
        inventory_skew=0.0,
    )

    with pytest.raises(ValidationError, match="quote ask"):
        Quote(
            quote_id="Q-1",
            etf="MEGA",
            bid=100.2,
            ask=100.1,
            bid_size=10_000,
            ask_size=10_000,
            fair_value=100.15,
            inav=100.15,
            premium_discount=0.0,
            staleness_ms=10,
            spread=spread,
            valid_until=utc_now() + timedelta(milliseconds=500),
            validity_ms=500,
        )


def test_latency_stamp_records_elapsed_time() -> None:
    """Latency stamps can be appended to immutable event models."""
    start = utc_now()
    stamp = stamp_emitted("tick_to_quote", at=start)
    processed = mark_processed(stamp, at=start + timedelta(milliseconds=7))
    tick = MarketTick(ticker="ABC", bid=10.0, ask=10.1, currency="USD").with_latency(processed)

    assert processed.elapsed_ms() == pytest.approx(7.0)
    assert tick.latency[0].hop == "tick_to_quote"
