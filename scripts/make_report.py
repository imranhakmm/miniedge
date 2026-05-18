"""Reference-data report for the current MiniEdge build."""

from __future__ import annotations

from pathlib import Path

from miniedge.refdata import load_clients, load_instruments


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    """Print a compact report over the configured ETFs and clients."""
    instruments = load_instruments(PROJECT_ROOT / "config" / "instruments.yaml")
    clients = load_clients(PROJECT_ROOT / "config" / "clients.yaml")
    total_adv = sum(instrument.adv_shares for instrument in instruments.instruments)
    total_credit = sum(client.credit_limit for client in clients.clients)

    print("MiniEdge reference-data report")
    print(f"etf_count={len(instruments.instruments)}")
    print(f"client_count={len(clients.clients)}")
    print(f"total_configured_adv={total_adv}")
    print(f"total_client_credit_limit={total_credit:,.2f}")
    print("symbols=" + ",".join(instrument.symbol for instrument in instruments.instruments))


if __name__ == "__main__":
    main()
