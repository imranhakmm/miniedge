# MiniEdge Architecture

MiniEdge is a synthetic but mechanically faithful ETF market-making platform. The
most complete runtime is the in-process scenario harness, which wires every service
through the same schemas and bus topics used by the multi-process design.

```mermaid
flowchart LR
    Harness["Scenario Harness<br/>run_scenario / replay"] --> MD["Market Data<br/>GBM + FX + ETF tape"]
    MD -->|"market.ticks<br/>market.fx<br/>market.etf_tape"| Bus["AbstractBus<br/>InProcess or Redis"]
    Bus --> Pricing["Pricing Engine<br/>iNAV / FV / spreads / RFQ price"]
    Pricing -->|"pricing.inav<br/>pricing.quotes<br/>pricing.create_redeem"| Bus
    Bus --> AMM["AMM Quoting Service<br/>cancel-replace / stale pull"]
    AMM -->|"venue.orders<br/>venue.cancels"| Bus
    Bus --> Venue["Venue Simulator<br/>price-time LOB"]
    Venue -->|"venue.events<br/>venue.book<br/>trades"| Bus
    ClientSim["Client Simulator<br/>RFQs + venue flow"] --> RFQ["RFQ Gateway<br/>FastAPI-ready"]
    RFQ -->|"RFQ request/response<br/>rfq.outcomes<br/>trades"| Bus
    Bus --> Booking["Booking Service<br/>validation / SQLite / hedges"]
    Booking -->|"booking.results<br/>hedge.instructions"| Bus
    Bus --> Risk["Risk Service<br/>positions / P&L / inventory"]
    Risk -->|"risk.positions<br/>risk.pnl<br/>risk.desk<br/>risk.inventory"| Bus
    Bus --> Pricing
    Harness -->|"events.jsonl<br/>edge_state.json"| Analytics["Analytics<br/>Polars + DuckDB"]
    Analytics -->|"EODReport JSON/MD"| UI["Streamlit Edge Board"]
    Booking -->|"booking.sqlite"| Analytics
```

## Request/Response vs Pub/Sub

RFQs are request/response because clients need immediate quote lifecycle answers.
Everything else is event-driven: market data, quotes, orders, fills, booking
results, hedge instructions, inventory, risk, and blotter state are pub/sub streams.
This mirrors a front-office platform where services can be scaled independently but
still traced by `correlation_id`.

## Storage Choices

SQLite stores booking truth: booked trades, booking exceptions, and hedge
instructions in `src/miniedge/booking/schema.sql` via SQLAlchemy Core. DuckDB stores
scenario analytics in `analytics.duckdb`, making the event log queryable without
running services. JSON/Markdown EOD reports are the portable review artifacts.

## Pricing Core

Market data uses one global factor plus deterministic constituent beta and
idiosyncratic noise. FX is generated only where a basket constituent currency
differs from the ETF listing currency. ETF tape is separate from exact iNAV: a
factor-driven proxy plus a mean-reverting premium process creates realistic
premium/discount.

`INAVCalculator` indexes constituent-to-ETF membership, so a constituent tick
revalues only impacted ETFs. Staleness is the age of the oldest contributing basket
leg. The spread model decomposes every quote into base, volatility, size, and
inventory-skew terms. RFQs reuse the same fair-value snapshot but add size impact,
client-tier multipliers, and last-look tolerance.

## Execution Layer

`src/miniedge/amm/matching.py` implements price-time priority: bids descending,
asks ascending, FIFO at each level, partial fills, market orders walking depth, and
fills at the passive order's price. Modify is cancel plus new order, so queue
priority is correctly lost. `AMMQuotingService` cancel-replaces quotes and pulls
stale orders when validity or iNAV staleness thresholds breach.

Noise flow pays spread. Informed flow looks ahead on the synthetic factor path and
therefore demonstrates adverse selection when fair value moves before cancel-replace
lands.

## RFQ, Booking, and Hedging

The RFQ gateway keeps an in-process quote store and exposes FastAPI endpoints. On
accept it rechecks current fair value; if the move exceeds configured bps tolerance,
the quote is rejected as `LASTLOOK_REJECT`.

The booking chain is ordered and composable: known instrument, positive quantity,
max clip, fat-finger price band, duplicate id, currency/settlement consistency, and
known counterparty. It short-circuits on first failure and persists both booked and
rejected trades. Booked ETF trades generate basket or futures-proxy hedge
instructions.

## Risk + Feedback Loop

Risk consumes booked trades only, maintains VWAP position state, publishes realised
and unrealised P&L, attributes spread/adverse-selection/inventory P&L, and emits
`InventoryState`. Pricing already consumes that topic: long inventory creates a
positive skew that shifts both bid and ask down; short inventory shifts both up.
The spread width is unchanged because inventory is directional pressure, not
uncertainty.

## M6 Scenario Harness

`src/miniedge/harness` runs the full pipeline and writes deterministic artifacts.
The four scenarios each encode a hypothesis:

- `calm_market`: tight quotes, low inventory, few AP signals.
- `vol_spike`: wider average quoted spreads and more adverse-selection pressure.
- `inventory_squeeze`: one-sided flow drives high utilisation, and skew regulates.
- `wide_basket_dislocation`: forced premium/gap fires creation/redemption signals and stale pulls.

Replay rebuilds the report from `events.jsonl`, producing identical structured
output for the same saved run.

## Edge Board

The Streamlit board reads `edge_state.json` written by the harness. This avoids
running long-lived asyncio consumers inside Streamlit's rerun model. Panels cover:
AMM quotes and spread breakdown, venue depth, RFQ pipeline, trade blotter, positions
and risk, P&L attribution, creation/redemption monitor, and latency percentiles.

## Analytics

`src/miniedge/analytics/reporting.py` uses polars transforms and DuckDB persistence
to compute RFQ capture rate, win rate by client tier, AMM/RFQ volume and immediate
P&L, markout at 1s/5s/30s, inventory utilisation, creation/redemption counts, and
latency percentiles.

## Latency & Where C++ Would Help

The hot paths are tick-to-iNAV-to-quote and order-to-match-to-fill. The design is
low-latency capable because the state is in memory, iNAV is incremental, quotes are
cancel-replaced deliberately, and messages carry latency stamps. I would profile
`pricing/inav.py` and `amm/matching.py` first. If Python dominated, the natural C++
targets are basket revaluation and matching, exposed by `pybind11`; the surrounding
Python services can remain orchestration and observability layers.

## What Is Synthetic and What Is Real

Real mechanics: ETF basket valuation, FX conversion, creation/redemption economics,
spread decomposition, price-time matching, RFQ last-look, booking validation, hedge
instructions, VWAP P&L, inventory skew, and event-sourced analytics.

Synthetic simplifications: market data is generated, client behaviour is a
probability model, credit is per-request not full exposure management, hedges are
instructions not executed, risk is a simple factor proxy, and Docker is currently a
demo/smoke deployment rather than every service as an independently scaled process.
