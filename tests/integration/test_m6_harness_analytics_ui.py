"""M6 scenario harness, analytics, replay, and Edge Board tests."""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from miniedge.analytics import build_eod_report
from miniedge.harness import replay_scenario, run_scenario_sync

PROJECT_ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location("blotter_app", PROJECT_ROOT / "ui" / "blotter_app.py")
assert _SPEC is not None and _SPEC.loader is not None
_BLOTTER = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_BLOTTER)
amm_board_rows = _BLOTTER.amm_board_rows
load_edge_state = _BLOTTER.load_edge_state
risk_rows = _BLOTTER.risk_rows
trade_blotter_rows = _BLOTTER.trade_blotter_rows

TS = datetime(2026, 1, 2, 8, 0, tzinfo=UTC)


def test_scenarios_run_and_hypotheses_hold(tmp_path: Path) -> None:
    """All final scenarios run end-to-end and satisfy directional hypotheses."""
    calm = run_scenario_sync("calm_market", seed=101, minutes=1, speed=1_000, output_root=tmp_path)
    vol = run_scenario_sync("vol_spike", seed=101, minutes=1, speed=1_000, output_root=tmp_path)
    squeeze = run_scenario_sync("inventory_squeeze", seed=101, minutes=1, speed=1_000, output_root=tmp_path)
    dislocation = run_scenario_sync(
        "wide_basket_dislocation",
        seed=101,
        minutes=1,
        speed=1_000,
        output_root=tmp_path,
    )

    for result in (calm, vol, squeeze, dislocation):
        assert result.report.booked_trades > 0
        assert result.report.total_trades > 0
        assert {"AMM", "RFQ"}.issubset(result.report.volume_by_channel)
        assert result.report.trace_correlation_id is not None
        assert result.report.rejected_validation_check == "PositiveQuantity"

    assert _average_half_spread(vol.events) > _average_half_spread(calm.events)
    assert _peak_inventory(squeeze.report.inventory_peak_abs_utilisation) > _peak_inventory(
        calm.report.inventory_peak_abs_utilisation
    )
    assert dislocation.report.create_redeem_signal_count > calm.report.create_redeem_signal_count


def test_replay_reproduces_identical_report(tmp_path: Path) -> None:
    """Replay from a saved event log recreates the same structured report."""
    result = run_scenario_sync("calm_market", seed=202, minutes=1, speed=1_000, output_root=tmp_path)
    replayed = replay_scenario(result.report.event_log_path)

    assert replayed.model_dump(mode="json") == result.report.model_dump(mode="json")


def test_analytics_known_dataset(tmp_path: Path) -> None:
    """Capture rate, channel split, markout, and latency work on known inputs."""
    events = [
        _event("rfq_response", {"rfq_id": "R1", "status": "QUOTED", "client_tier": "tier_1", "ts": _ts(0)}),
        _event("rfq_outcome", {"rfq_id": "R1", "final_status": "ACCEPTED", "trade_id": "T2", "correlation_id": "cid-rfq", "ts": _ts(0)}),
        _event("trade", _trade("T1", "AMM", "SELL", 100, 101.0, 100.0, 0)),
        _event("trade", _trade("T2", "RFQ", "BUY", 50, 99.0, 100.0, 0)),
        _event("booking_result", {"trade_id": "T1", "status": "BOOKED", "correlation_id": "cid-t1", "booked_ts": _ts(0)}),
        _event("booking_result", {"trade_id": "T2", "status": "BOOKED", "correlation_id": "cid-rfq", "booked_ts": _ts(0)}),
        _event("quote", {"etf": "MEGA", "fair_value": 102.0, "half_spread": 0.1, "ts": _ts(1)}),
        _event("inventory", {"etf": "MEGA", "utilisation": 0.25, "ts": _ts(0)}),
        _event("pnl", {"etf": "MEGA", "realised_pnl": 0.0, "unrealised_pnl": 10.0, "spread_pnl": 150.0, "adverse_selection_pnl": 0.0, "inventory_pnl": -140.0, "residual_pnl": 0.0, "ts": _ts(0)}),
    ]

    report = build_eod_report(
        events=events,
        scenario="unit",
        seed=1,
        minutes=1,
        speed=1_000,
        run_id="unit_seed1",
        hypothesis="known answers",
        output_dir=tmp_path / "unit",
    )

    assert report.rfq_capture_rate == 1.0
    assert report.win_rate_by_client_tier["tier_1"] == 1.0
    assert report.volume_by_channel == {"AMM": 100, "RFQ": 50}
    assert report.pnl_by_channel == {"AMM": 100.0, "RFQ": 50.0}
    assert report.markout_bps["1s"] == 0.0
    assert report.inventory_peak_abs_utilisation["MEGA"] == 0.25


def test_edge_board_loaders_against_sample_run(tmp_path: Path) -> None:
    """The Streamlit data-loading helpers can read a scenario snapshot."""
    result = run_scenario_sync("calm_market", seed=303, minutes=1, speed=1_000, output_root=tmp_path)
    state = load_edge_state(result.output_dir / "edge_state.json")

    assert amm_board_rows(state)
    assert trade_blotter_rows(state)
    assert risk_rows(state)


def _average_half_spread(events: list[dict[str, Any]]) -> float:
    values = [event["payload"]["half_spread"] for event in events if event["type"] == "quote"]
    return sum(values) / len(values)


def _peak_inventory(values: dict[str, float]) -> float:
    return max(values.values() or [0.0])


def _event(event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {"type": event_type, "ts": str(payload.get("ts", TS.isoformat())), "payload": payload}


def _trade(
    trade_id: str,
    channel: str,
    side: str,
    quantity: int,
    price: float,
    fair_value: float,
    offset_seconds: int,
) -> dict[str, Any]:
    return {
        "trade_id": trade_id,
        "etf": "MEGA",
        "channel": channel,
        "side": side,
        "quantity": quantity,
        "price": price,
        "fair_value_at_trade": fair_value,
        "ts": _ts(offset_seconds),
        "correlation_id": f"cid-{trade_id}",
    }


def _ts(offset_seconds: int) -> str:
    return (TS + timedelta(seconds=offset_seconds)).isoformat()
