"""Streamlit Edge Board for the latest MiniEdge scenario run.

The board reads a rolling snapshot (`edge_state.json`) written by the in-process
scenario harness. Streamlit reruns scripts frequently and does not naturally host
long-lived asyncio bus subscriptions, so the harness owns live collection and the
UI stays a read-only blotter over deterministic run state.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import streamlit as st

from miniedge.harness import latest_run_dir
from miniedge.refdata import load_settings

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def load_edge_state(path: str | Path | None = None) -> dict[str, Any]:
    """Load the latest Edge Board snapshot produced by the scenario harness."""
    if path is not None:
        snapshot_path = Path(path)
    else:
        run_dir = latest_run_dir()
        if run_dir is None:
            return _empty_state()
        snapshot_path = run_dir / "edge_state.json"
    if not snapshot_path.exists():
        return _empty_state()
    payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        return payload
    return _empty_state()


def amm_board_rows(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Return AMM quote rows with spread decomposition for display/tests."""
    rows: list[dict[str, Any]] = []
    inavs = {item["etf"]: item for item in state.get("inavs", [])}
    for quote in state.get("quotes", []):
        spread = quote.get("spread") or {}
        inav = inavs.get(quote["etf"], {})
        rows.append(
            {
                "ETF": quote["etf"],
                "Bid": quote["bid"],
                "Ask": quote["ask"],
                "Fair": quote["fair_value"],
                "iNAV": quote.get("inav", inav.get("inav", 0.0)),
                "Stale ms": quote["staleness_ms"],
                "Half spread": quote["half_spread"],
                "Base": quote["base_spread_component"],
                "Vol": quote["vol_component"],
                "Size": quote["size_component"],
                "Skew": quote["inventory_skew"],
                "Vol mult": spread.get("volatility_multiplier", 0.0),
            }
        )
    return sorted(rows, key=lambda row: str(row["ETF"]))


def trade_blotter_rows(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Return joined trade/booking rows for the blotter."""
    bookings = {item["trade_id"]: item for item in state.get("bookings", [])}
    rows: list[dict[str, Any]] = []
    for trade in state.get("trades", []):
        booking = bookings.get(trade["trade_id"], {})
        rows.append(
            {
                "Trade ID": trade["trade_id"],
                "ETF": trade["etf"],
                "Channel": trade["channel"],
                "Side": trade["side"],
                "Qty": trade["quantity"],
                "Price": trade["price"],
                "Fair": trade["fair_value_at_trade"],
                "Booking": booking.get("status", "PENDING"),
                "Failed check": booking.get("failed_check") or "",
                "Correlation": trade.get("correlation_id", ""),
            }
        )
    return rows


def rfq_pipeline_rows(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Return RFQ response/outcome rows with status and client tier."""
    outcomes = {item["rfq_id"]: item for item in state.get("rfq_outcomes", [])}
    rows: list[dict[str, Any]] = []
    for response in state.get("rfq_responses", []):
        outcome = outcomes.get(response["rfq_id"], {})
        rows.append(
            {
                "RFQ": response["rfq_id"],
                "Client": response.get("client_id", ""),
                "Tier": response.get("client_tier", ""),
                "ETF": response["etf"],
                "Side": response["side"],
                "Qty": response["quantity"],
                "Quoted": response["quoted_price"],
                "Fair": response["fair_value_at_quote"],
                "State": outcome.get("final_status", response["status"]),
                "Trade": outcome.get("trade_id") or "",
            }
        )
    return rows


def risk_rows(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Return position, inventory, and P&L rows."""
    inventories = {item["etf"]: item for item in state.get("inventories", [])}
    pnl = {item["etf"]: item for item in state.get("pnl", [])}
    rows: list[dict[str, Any]] = []
    for position in state.get("positions", []):
        inventory = inventories.get(position["etf"], {})
        breakdown = pnl.get(position["etf"], {})
        rows.append(
            {
                "ETF": position["etf"],
                "Net": position["net_qty"],
                "Utilisation": inventory.get("utilisation", 0.0),
                "VWAP": position["vwap_cost"],
                "Mark": position["mark_price"],
                "Realised": position["realised_pnl"],
                "Unrealised": position["unrealised_pnl"],
                "Spread P&L": breakdown.get("spread_pnl", 0.0),
                "Adverse": breakdown.get("adverse_selection_pnl", 0.0),
                "Inventory P&L": breakdown.get("inventory_pnl", 0.0),
                "Residual": breakdown.get("residual_pnl", 0.0),
            }
        )
    return sorted(rows, key=lambda row: str(row["ETF"]))


def main() -> None:
    """Render the Streamlit Edge Board."""
    st.set_page_config(page_title="MiniEdge Edge Board", layout="wide")
    state = load_edge_state()
    report = state.get("report", {})
    settings = load_settings(PROJECT_ROOT / "config" / "settings.yaml")

    st.title("MiniEdge Edge Board")
    st.caption("Snapshot-backed live board for the latest deterministic scenario run.")
    if not report:
        st.warning("No scenario snapshot found. Run `make demo` first.")
        return

    left, mid, right, far = st.columns(4)
    left.metric("Scenario", report.get("scenario", "-"))
    mid.metric("Trades", report.get("total_trades", 0))
    right.metric("RFQ Capture", f"{report.get('rfq_capture_rate', 0.0):.1%}")
    far.metric("Create/Redeem", report.get("create_redeem_signal_count", 0))

    st.subheader("AMM Board")
    st.dataframe(amm_board_rows(state), use_container_width=True, hide_index=True)

    st.subheader("Venue Depth")
    selected = st.selectbox(
        "ETF",
        sorted({row["ETF"] for row in amm_board_rows(state)}) or ["MEGA"],
    )
    book = next((item for item in state.get("books", []) if item.get("etf") == selected), None)
    depth_left, depth_right = st.columns(2)
    depth_left.caption("Bids")
    depth_left.dataframe((book or {}).get("bids", []), use_container_width=True, hide_index=True)
    depth_right.caption("Asks")
    depth_right.dataframe((book or {}).get("asks", []), use_container_width=True, hide_index=True)

    st.subheader("RFQ Pipeline")
    st.dataframe(rfq_pipeline_rows(state), use_container_width=True, hide_index=True)

    st.subheader("Trade Blotter")
    st.dataframe(trade_blotter_rows(state), use_container_width=True, hide_index=True)

    st.subheader("Positions & Risk")
    st.caption(f"Soft utilisation limit: {settings.risk.soft_utilisation_limit:.0%}")
    st.dataframe(risk_rows(state), use_container_width=True, hide_index=True)

    st.subheader("Creation / Redemption Monitor")
    signals = [
        signal
        for signal in state.get("signals", [])
        if signal.get("direction") in {"CREATE", "REDEEM"}
    ]
    st.dataframe(signals, use_container_width=True, hide_index=True)

    st.subheader("Latency")
    st.dataframe(report.get("latency_reports", []), use_container_width=True, hide_index=True)

    st.subheader("Report Paths")
    st.code(
        f"JSON: {report.get('json_report_path')}\n"
        f"Markdown: {report.get('markdown_report_path')}\n"
        f"DuckDB: {report.get('duckdb_path')}"
    )


def _empty_state() -> dict[str, Any]:
    return {
        "report": {},
        "quotes": [],
        "inavs": [],
        "books": [],
        "trades": [],
        "bookings": [],
        "positions": [],
        "inventories": [],
        "pnl": [],
        "signals": [],
        "rfq_responses": [],
        "rfq_outcomes": [],
    }


if __name__ == "__main__":
    main()
