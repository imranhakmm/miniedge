# MiniEdge

MiniEdge is a synthetic ETF electronic market-making and RFQ platform simulator.
It is designed as an inspectable learning artifact for front-office Python work:
market data, iNAV pricing, AMM quotes, RFQs, booking, risk, analytics, and an Edge
Board blotter all run locally with deterministic synthetic data.

## Current Milestone

M1 builds the foundation:

- Shared pydantic schemas for market data, pricing, RFQ, trade, booking, risk, and configuration.
- An `AbstractBus` with in-process and Redis pub/sub implementations.
- Typed reference-data and settings loaders from YAML.
- Structured JSON logging, correlation IDs, and latency stamps.
- Foundation tests for schemas, refdata, and the in-process bus.

Later milestones add market-data simulation, pricing, AMM, RFQ, booking, risk,
the Streamlit blotter, scenario harness, and analytics reports.

## Quick Start

```bash
make install
make test
make lint
```

## Scenario Menu

The scenario harness lands in M6 and will support:

- `calm_market`
- `vol_spike`
- `inventory_squeeze`
- `wide_basket_dislocation`

For the interview map, see `docs/LEARNING_MAP.md`.
