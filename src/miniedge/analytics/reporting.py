"""Polars/DuckDB end-of-day analytics for MiniEdge scenario runs."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import polars as pl

from miniedge.schemas import EODReport, LatencyReport, Side

REPORT_TS = datetime(2026, 1, 2, 17, 0, tzinfo=UTC)


def build_eod_report(
    *,
    events: list[dict[str, Any]],
    scenario: str,
    seed: int,
    minutes: int,
    speed: float,
    run_id: str,
    hypothesis: str,
    output_dir: Path,
) -> EODReport:
    """Compute deterministic EOD analytics from a completed scenario event log."""
    output_dir.mkdir(parents=True, exist_ok=True)
    event_log_path = output_dir / "events.jsonl"
    duckdb_path = output_dir / "analytics.duckdb"
    json_report_path = output_dir / "eod_report.json"
    markdown_report_path = output_dir / "eod_report.md"

    trades = [_payload(event) for event in events if event["type"] == "trade"]
    bookings = [_payload(event) for event in events if event["type"] == "booking_result"]
    rfq_responses = [_payload(event) for event in events if event["type"] == "rfq_response"]
    rfq_outcomes = [_payload(event) for event in events if event["type"] == "rfq_outcome"]
    quotes = [_payload(event) for event in events if event["type"] == "quote"]
    inventories = [_payload(event) for event in events if event["type"] == "inventory"]
    pnl_events = [_payload(event) for event in events if event["type"] == "pnl"]
    signals = [_payload(event) for event in events if event["type"] == "create_redeem_signal"]

    quoted_rfq_ids = {
        str(item["rfq_id"])
        for item in rfq_responses
        if item.get("status") == "QUOTED"
    }
    accepted_rfq_ids = {
        str(item["rfq_id"])
        for item in rfq_outcomes
        if item.get("final_status") == "ACCEPTED"
    }
    rfq_capture_rate = _ratio(len(accepted_rfq_ids), len(quoted_rfq_ids))
    win_rate_by_tier = _win_rate_by_tier(rfq_responses, accepted_rfq_ids)
    booked_trade_ids = {
        str(item["trade_id"]) for item in bookings if item.get("status") == "BOOKED"
    }
    rejected_bookings = [item for item in bookings if item.get("status") == "REJECTED"]
    booked_trades = [item for item in trades if str(item["trade_id"]) in booked_trade_ids]

    report = EODReport(
        scenario=scenario,
        seed=seed,
        minutes=minutes,
        speed=speed,
        run_id=run_id,
        hypothesis=hypothesis,
        output_dir=str(output_dir),
        event_log_path=str(event_log_path),
        duckdb_path=str(duckdb_path),
        json_report_path=str(json_report_path),
        markdown_report_path=str(markdown_report_path),
        total_trades=len(trades),
        booked_trades=len(booked_trade_ids),
        rejected_trades=len(rejected_bookings),
        rfq_capture_rate=rfq_capture_rate,
        win_rate_by_client_tier=win_rate_by_tier,
        volume_by_channel=_volume_by_channel(booked_trades),
        pnl_by_channel=_pnl_by_channel(booked_trades),
        markout_bps=_markout_bps(booked_trades, quotes),
        pnl_attribution=_pnl_attribution(pnl_events),
        inventory_avg_abs_utilisation=_inventory_avg_abs(inventories),
        inventory_peak_abs_utilisation=_inventory_peak_abs(inventories),
        latency_reports=_latency_reports(events),
        create_redeem_signal_count=sum(1 for item in signals if item.get("direction") != "NONE"),
        create_redeem_estimated_edge_bps=sum(
            float(item.get("estimated_edge_bps", 0.0))
            for item in signals
            if item.get("direction") != "NONE"
        ),
        trace_correlation_id=_trace_correlation_id(rfq_outcomes, bookings),
        rejected_validation_check=(
            str(rejected_bookings[0].get("failed_check")) if rejected_bookings else None
        ),
        ts=REPORT_TS,
        created_at=REPORT_TS,
        correlation_id=f"cid-report-{scenario}-{seed}",
    )
    _write_event_log(events, event_log_path)
    write_report(report, events=events)
    _write_duckdb(duckdb_path, events, booked_trades, bookings, rfq_responses, rfq_outcomes)
    return report


def write_report(report: EODReport, *, events: list[dict[str, Any]]) -> None:
    """Write JSON and Markdown reports for review and replay."""
    json_path = Path(report.json_report_path)
    markdown_path = Path(report.markdown_report_path)
    json_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    markdown_path.write_text(_markdown_report(report, events), encoding="utf-8")


def load_event_log(path: str | Path) -> list[dict[str, Any]]:
    """Load a scenario event log written by the harness."""
    rows: list[dict[str, Any]] = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def load_report(path: str | Path) -> EODReport:
    """Load a structured EOD report from JSON."""
    return EODReport.model_validate_json(Path(path).read_text(encoding="utf-8"))


def _payload(event: dict[str, Any]) -> dict[str, Any]:
    payload = event.get("payload", {})
    if not isinstance(payload, dict):
        return {}
    return payload


def _ratio(numerator: int, denominator: int) -> float:
    if denominator == 0:
        return 0.0
    return numerator / denominator


def _win_rate_by_tier(
    rfq_responses: list[dict[str, Any]],
    accepted_rfq_ids: set[str],
) -> dict[str, float]:
    quoted_by_tier: defaultdict[str, int] = defaultdict(int)
    accepted_by_tier: defaultdict[str, int] = defaultdict(int)
    for response in rfq_responses:
        if response.get("status") != "QUOTED":
            continue
        tier = str(response.get("client_tier", "unknown"))
        quoted_by_tier[tier] += 1
        if str(response["rfq_id"]) in accepted_rfq_ids:
            accepted_by_tier[tier] += 1
    return {
        tier: _ratio(accepted_by_tier[tier], quoted)
        for tier, quoted in sorted(quoted_by_tier.items())
    }


def _volume_by_channel(trades: list[dict[str, Any]]) -> dict[str, int]:
    frame = _frame(trades)
    if frame.is_empty():
        return {}
    grouped = frame.group_by("channel").agg(pl.col("quantity").sum().alias("volume"))
    return {str(row["channel"]): int(row["volume"]) for row in grouped.to_dicts()}


def _pnl_by_channel(trades: list[dict[str, Any]]) -> dict[str, float]:
    pnl: defaultdict[str, float] = defaultdict(float)
    for trade in trades:
        sign = 1.0 if trade.get("side") == Side.SELL.value else -1.0
        edge = (float(trade["price"]) - float(trade["fair_value_at_trade"])) * sign
        pnl[str(trade["channel"])] += edge * int(trade["quantity"])
    return dict(sorted(pnl.items()))


def _markout_bps(trades: list[dict[str, Any]], quotes: list[dict[str, Any]]) -> dict[str, float]:
    quote_by_etf: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for quote in quotes:
        quote_by_etf[str(quote["etf"])].append(quote)
    for etf_quotes in quote_by_etf.values():
        etf_quotes.sort(key=lambda item: _parse_ts(str(item["ts"])))
    horizons = {"1s": 1.0, "5s": 5.0, "30s": 30.0}
    results: dict[str, float] = {}
    for label, seconds in horizons.items():
        values: list[float] = []
        for trade in trades:
            future = _future_fair_value(
                quote_by_etf[str(trade["etf"])],
                _parse_ts(str(trade["ts"])) + timedelta(seconds=seconds),
            )
            if future is None:
                continue
            sign = 1.0 if trade.get("side") == Side.SELL.value else -1.0
            fair_value = float(trade["fair_value_at_trade"])
            values.append((fair_value - future) * sign / fair_value * 10_000.0)
        results[label] = sum(values) / len(values) if values else 0.0
    return results


def _future_fair_value(quotes: list[dict[str, Any]], target_ts: datetime) -> float | None:
    if not quotes:
        return None
    for quote in quotes:
        if _parse_ts(str(quote["ts"])) >= target_ts:
            return float(quote["fair_value"])
    return float(quotes[-1]["fair_value"])


def _pnl_attribution(pnl_events: list[dict[str, Any]]) -> dict[str, float]:
    latest_by_etf: dict[str, dict[str, Any]] = {}
    for event in pnl_events:
        latest_by_etf[str(event["etf"])] = event
    keys = (
        "realised_pnl",
        "unrealised_pnl",
        "spread_pnl",
        "adverse_selection_pnl",
        "inventory_pnl",
        "residual_pnl",
    )
    return {
        key: sum(float(event.get(key, 0.0)) for event in latest_by_etf.values())
        for key in keys
    }


def _inventory_avg_abs(inventories: list[dict[str, Any]]) -> dict[str, float]:
    frame = _frame(
        [
            {"etf": item["etf"], "abs_utilisation": abs(float(item.get("utilisation", 0.0)))}
            for item in inventories
        ]
    )
    if frame.is_empty():
        return {}
    grouped = frame.group_by("etf").agg(pl.col("abs_utilisation").mean().alias("avg_abs"))
    return {str(row["etf"]): float(row["avg_abs"]) for row in grouped.to_dicts()}


def _inventory_peak_abs(inventories: list[dict[str, Any]]) -> dict[str, float]:
    frame = _frame(
        [
            {"etf": item["etf"], "abs_utilisation": abs(float(item.get("utilisation", 0.0)))}
            for item in inventories
        ]
    )
    if frame.is_empty():
        return {}
    grouped = frame.group_by("etf").agg(pl.col("abs_utilisation").max().alias("peak_abs"))
    return {str(row["etf"]): float(row["peak_abs"]) for row in grouped.to_dicts()}


def _latency_reports(events: list[dict[str, Any]]) -> tuple[LatencyReport, ...]:
    samples: defaultdict[str, list[float]] = defaultdict(list)
    for event in events:
        for stamp in _payload(event).get("latency", ()):
            if not isinstance(stamp, dict):
                continue
            hop = str(stamp.get("hop", "unknown"))
            emitted = stamp.get("t_emitted")
            processed = stamp.get("t_processed") or stamp.get("t_received") or emitted
            if emitted is None or processed is None:
                continue
            elapsed = max(0.0, (_parse_ts(str(processed)) - _parse_ts(str(emitted))).total_seconds() * 1_000.0)
            samples[hop].append(elapsed)
    if not samples:
        samples["synthetic.end_to_end"].append(0.0)
    return tuple(
        LatencyReport(
            hop_name=hop,
            p50_ms=_percentile(values, 0.50),
            p95_ms=_percentile(values, 0.95),
            p99_ms=_percentile(values, 0.99),
            sample_count=len(values),
            ts=REPORT_TS,
        )
        for hop, values in sorted(samples.items())
    )


def _trace_correlation_id(
    rfq_outcomes: list[dict[str, Any]],
    bookings: list[dict[str, Any]],
) -> str | None:
    booked_ids = {
        str(item["trade_id"]) for item in bookings if item.get("status") == "BOOKED"
    }
    for outcome in rfq_outcomes:
        trade_id = outcome.get("trade_id")
        if trade_id is not None and str(trade_id) in booked_ids:
            return str(outcome.get("correlation_id"))
    return None


def _frame(rows: list[dict[str, Any]]) -> pl.DataFrame:
    if not rows:
        return pl.DataFrame()
    return pl.DataFrame(rows)


def _parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _percentile(values: list[float], quantile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * quantile)))
    return float(ordered[index])


def _write_event_log(events: list[dict[str, Any]], path: Path) -> None:
    path.write_text(
        "".join(json.dumps(event, sort_keys=True) + "\n" for event in events),
        encoding="utf-8",
    )


def _write_duckdb(
    path: Path,
    events: list[dict[str, Any]],
    trades: list[dict[str, Any]],
    bookings: list[dict[str, Any]],
    rfq_responses: list[dict[str, Any]],
    rfq_outcomes: list[dict[str, Any]],
) -> None:
    if path.exists():
        path.unlink()
    connection = duckdb.connect(str(path))
    try:
        connection.execute("CREATE TABLE events(type VARCHAR, ts VARCHAR, payload_json VARCHAR)")
        connection.executemany(
            "INSERT INTO events VALUES (?, ?, ?)",
            [
                (event["type"], event.get("ts", ""), json.dumps(event.get("payload", {}), sort_keys=True))
                for event in events
            ],
        )
        _write_rows(connection, "trades", trades)
        _write_rows(connection, "booking_results", bookings)
        _write_rows(connection, "rfq_responses", rfq_responses)
        _write_rows(connection, "rfq_outcomes", rfq_outcomes)
    finally:
        connection.close()


def _write_rows(connection: duckdb.DuckDBPyConnection, table: str, rows: list[dict[str, Any]]) -> None:
    connection.execute(f"CREATE TABLE {table}(payload_json VARCHAR)")
    if rows:
        connection.executemany(
            f"INSERT INTO {table} VALUES (?)",
            [(json.dumps(row, sort_keys=True),) for row in rows],
        )


def _markdown_report(report: EODReport, events: list[dict[str, Any]]) -> str:
    lines = [
        f"# MiniEdge EOD Report: {report.scenario}",
        "",
        f"- Seed: `{report.seed}`",
        f"- Hypothesis: {report.hypothesis}",
        f"- Total trades: `{report.total_trades}`",
        f"- Booked / rejected: `{report.booked_trades}` / `{report.rejected_trades}`",
        f"- RFQ capture rate: `{report.rfq_capture_rate:.1%}`",
        f"- Create/redeem signals: `{report.create_redeem_signal_count}`",
        "",
        "## Channel Split",
    ]
    for channel, volume in sorted(report.volume_by_channel.items()):
        pnl = report.pnl_by_channel.get(channel, 0.0)
        lines.append(f"- `{channel}` volume `{volume}`, immediate P&L `{pnl:.2f}`")
    lines.extend(["", "## P&L Attribution"])
    for key, value in sorted(report.pnl_attribution.items()):
        lines.append(f"- `{key}`: `{value:.2f}`")
    lines.extend(["", "## Markout"])
    for key, value in sorted(report.markout_bps.items()):
        lines.append(f"- `{key}`: `{value:.4f}` bps")
    lines.extend(["", "## Traceability"])
    lines.append(f"- RFQ trace correlation id: `{report.trace_correlation_id or '-'}`")
    lines.append(f"- Rejected validation check: `{report.rejected_validation_check or '-'}`")
    lines.append(f"- Event count: `{len(events)}`")
    return "\n".join(lines) + "\n"
