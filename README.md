# MiniEdge

MiniEdge is a deterministic, synthetic ETF electronic market-making and RFQ
platform simulator. It models the core front-office workflow: synthetic market
data, iNAV pricing, AMM quote streaming, a venue simulator, client RFQs, booking
validation, hedging, risk, inventory-skew feedback, scenario replay, analytics,
and a Streamlit Edge Board.

Everything is local and synthetic: no real market data, no paid APIs, no exchange
connectivity. A fixed `--seed` reproduces the same trades, P&L, and report.

## Quick Start

```bash
make install
make test
make lint
make demo
make report
make blotter
```

`make demo` runs the full in-process pipeline for `calm_market` and prints paths to:

- `events.jsonl` deterministic event log
- `analytics.duckdb` queryable EOD store
- `eod_report.json` structured report
- `eod_report.md` readable report
- `edge_state.json` snapshot used by the Edge Board

## Scenario Menu

```bash
make scenario SCENARIO=calm_market
make scenario SCENARIO=vol_spike
make scenario SCENARIO=inventory_squeeze
make scenario SCENARIO=wide_basket_dislocation
```

- `calm_market`: low vol, balanced flow, tight quotes, modest inventory.
- `vol_spike`: higher realised basket vol, wider quotes, more adverse-selection pressure.
- `inventory_squeeze`: one-sided client buying forces desk inventory and shows quote skew regulating exposure.
- `wide_basket_dislocation`: constituent/tape dislocation fires creation/redemption signals and stale-pull behaviour.

## Component Map

- Market data: `src/miniedge/marketdata`
- Pricing/iNAV/spreads/RFQ price: `src/miniedge/pricing`
- AMM venue and matching: `src/miniedge/amm`
- RFQ gateway: `src/miniedge/rfq`
- Booking, validation, hedging: `src/miniedge/booking`
- Risk and inventory feedback: `src/miniedge/risk`
- Client simulator: `src/miniedge/clientsim`
- Scenario harness and replay: `src/miniedge/harness`
- Analytics and EOD report: `src/miniedge/analytics`
- Edge Board: `ui/blotter_app.py`

## Docker

`docker-compose up` starts Redis and the Streamlit Edge Board container. The main
trading-day composition is intentionally the deterministic in-process harness; it
is the most complete path today. To run the scenario container as well:

```bash
docker-compose --profile scenario up --build
```

A true multi-process Redis deployment for every service is the next infrastructure
step; the service bus contracts are already in place.

## Interview Docs

- `docs/ARCHITECTURE.md`: final system diagram, design decisions, latency and synthetic boundaries.
- `docs/LEARNING_MAP.md`: BNPP job-description responsibilities mapped to concrete files.
- `docs/INTERVIEW_NOTES.md`: concise Q&A grouped by architecture, pricing, execution, RFQ/booking, risk, analytics, and next steps.
