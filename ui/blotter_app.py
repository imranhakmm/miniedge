"""Streamlit Edge Board entry point."""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from miniedge.refdata import load_clients, load_instruments, load_settings


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    """Render the current foundation state for the Edge Board."""
    st.set_page_config(page_title="MiniEdge Edge Board", layout="wide")
    st.title("MiniEdge Edge Board")
    st.caption("M2 foundation and pricing view: reference data, client tiers, and runtime settings.")

    instruments = load_instruments(PROJECT_ROOT / "config" / "instruments.yaml")
    clients = load_clients(PROJECT_ROOT / "config" / "clients.yaml")
    settings = load_settings(PROJECT_ROOT / "config" / "settings.yaml")

    etf_rows = [
        {
            "symbol": instrument.symbol,
            "tier": instrument.liquidity_tier.value,
            "currency": instrument.listing_currency,
            "adv": instrument.adv_shares,
            "max_clip": instrument.max_clip_size,
            "inventory_limit": instrument.inventory_limit,
            "basket_legs": len(instrument.basket),
        }
        for instrument in instruments.instruments
    ]
    client_rows = [
        {
            "client_id": client.client_id,
            "tier": client.tier.value,
            "credit_limit": client.credit_limit,
            "spread_multiplier": client.spread_multiplier,
            "active": client.active,
        }
        for client in clients.clients
    ]

    left, middle, right = st.columns(3)
    left.metric("Configured ETFs", len(etf_rows))
    middle.metric("Configured clients", len(client_rows))
    right.metric("RFQ validity", f"{settings.rfq.validity_ms} ms")

    st.subheader("ETF Universe")
    st.dataframe(etf_rows, use_container_width=True, hide_index=True)
    st.subheader("Client Roster")
    st.dataframe(client_rows, use_container_width=True, hide_index=True)


if __name__ == "__main__":
    main()
