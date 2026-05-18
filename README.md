# MiniEdge

MiniEdge is a synthetic ETF electronic market-making and RFQ platform simulator.
It is designed as an inspectable learning artifact for front-office Python work:
market data, iNAV pricing, AMM quotes, RFQs, booking, risk, analytics, and an Edge
Board blotter all run locally with deterministic synthetic data.

## Current Milestone

M5 closes the trading loop with risk and client flow:

- A Risk service consumes booked trades and publishes positions, P&L, desk risk, and `InventoryState`.
- The inventory-skew feedback loop is live: long inventory shifts bid/ask down without widening spread.
- A deterministic client simulator generates price-sensitive RFQs and venue flow.
- P&L is attributed into spread capture, adverse selection markout, and inventory P&L.
- Bus-driven demos now include `make pricing-demo`, `make amm-demo`, `make rfq-demo`, and `make risk-demo`.

The final milestone adds the Streamlit Edge Board, scenario harness, and analytics reports.

## Quick Start

```bash
make install
make test
make lint
make pricing-demo
make amm-demo
make rfq-demo
make risk-demo
```

## Scenario Menu

The scenario harness lands in M6 and will support:

- `calm_market`
- `vol_spike`
- `inventory_squeeze`
- `wide_basket_dislocation`

For the interview map, see `docs/LEARNING_MAP.md`.
