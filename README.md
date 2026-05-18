# MiniEdge

MiniEdge is a synthetic ETF electronic market-making and RFQ platform simulator.
It is designed as an inspectable learning artifact for front-office Python work:
market data, iNAV pricing, AMM quotes, RFQs, booking, risk, analytics, and an Edge
Board blotter all run locally with deterministic synthetic data.

## Current Milestone

M4 builds the RFQ and booking layer:

- A FastAPI RFQ gateway with quote lifecycle, expiry, explicit reject, accept, and last-look.
- RFQ trades emitted on the shared `trades` topic with end-to-end correlation IDs.
- A composable booking validation chain with one small check per control.
- SQLite persistence for booked trades, booking exceptions, and hedge instructions.
- Basket hedge generation for booked ETF trades.
- Bus-driven demos via `make pricing-demo`, `make amm-demo`, and `make rfq-demo`.

Later milestones add risk feedback, client simulation, the Streamlit blotter,
scenario harness, and analytics reports.

## Quick Start

```bash
make install
make test
make lint
make pricing-demo
make amm-demo
make rfq-demo
```

## Scenario Menu

The scenario harness lands in M6 and will support:

- `calm_market`
- `vol_spike`
- `inventory_squeeze`
- `wide_basket_dislocation`

For the interview map, see `docs/LEARNING_MAP.md`.
