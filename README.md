# MiniEdge

MiniEdge is a synthetic ETF electronic market-making and RFQ platform simulator.
It is designed as an inspectable learning artifact for front-office Python work:
market data, iNAV pricing, AMM quotes, RFQs, booking, risk, analytics, and an Edge
Board blotter all run locally with deterministic synthetic data.

## Current Milestone

M3 builds the AMM execution layer:

- A price-time priority limit order book with FIFO levels, partial fills, market walks, and cancels.
- A venue service that turns desk fills into `Trade` messages on the shared bus.
- An AMM quoting service with cancel-replace and stale-quote pulls.
- Deterministic noise and informed flow agents for spread capture and adverse-selection demos.
- Bus-driven demos via `make pricing-demo` and `make amm-demo`.

Later milestones add the RFQ gateway, booking/validation, risk feedback, client
simulation, the Streamlit blotter, scenario harness, and analytics reports.

## Quick Start

```bash
make install
make test
make lint
make pricing-demo
make amm-demo
```

## Scenario Menu

The scenario harness lands in M6 and will support:

- `calm_market`
- `vol_spike`
- `inventory_squeeze`
- `wide_basket_dislocation`

For the interview map, see `docs/LEARNING_MAP.md`.
