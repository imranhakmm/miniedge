# MiniEdge

MiniEdge is a synthetic ETF electronic market-making and RFQ platform simulator.
It is designed as an inspectable learning artifact for front-office Python work:
market data, iNAV pricing, AMM quotes, RFQs, booking, risk, analytics, and an Edge
Board blotter all run locally with deterministic synthetic data.

## Current Milestone

M2 builds the market-data and pricing core:

- Deterministic correlated constituent and FX ticks from a seeded factor model.
- Synthetic ETF tape prices with a mean-reverting premium/discount process.
- Incremental ETF iNAV revaluation with FX conversion and staleness metrics.
- Fair value, decomposed quote spreads, inventory skew wiring, RFQ pricing, and AP create/redeem signals.
- A bus-driven pricing demo via `make pricing-demo`.

Later milestones add AMM venue simulation, RFQ gateway, booking, risk feedback,
client simulation, the Streamlit blotter, scenario harness, and analytics reports.

## Quick Start

```bash
make install
make test
make lint
make pricing-demo
```

## Scenario Menu

The scenario harness lands in M6 and will support:

- `calm_market`
- `vol_spike`
- `inventory_squeeze`
- `wide_basket_dislocation`

For the interview map, see `docs/LEARNING_MAP.md`.
