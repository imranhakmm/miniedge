# MiniEdge Architecture

M1 establishes the contracts and plumbing that later services will use.

```mermaid
flowchart LR
    MD["Market Data Service"] -->|"market.ticks, market.fx"| Bus["AbstractBus"]
    Bus --> Pricing["Pricing Engine"]
    Pricing -->|"pricing.inav, pricing.quotes, pricing.create_redeem"| Bus
    Bus --> AMM["AMM Service"]
    RFQ["RFQ Gateway"] -->|"request/response"| Pricing
    RFQ -->|"trades"| Bus
    AMM -->|"trades"| Bus
    Bus --> Booking["Booking Service"]
    Booking -->|"booking.results, hedge.instructions"| Bus
    Bus --> Risk["Risk Service"]
    Risk -->|"risk.inventory"| Bus
    Bus --> UI["Streamlit Edge Board"]
```

The request/response split is intentional: RFQ endpoints are client-facing and need
explicit lifecycle responses, while ticks, quotes, trades, inventory, and booking
events are naturally pub/sub streams.

Storage design: SQLite will hold reference data and the booking store with simple
versioned SQL migrations; DuckDB will serve analytics and blotter queries over
columnar trade and latency snapshots. Redis is the multi-process bus, and the
in-process bus gives deterministic single-process debugging.

Latency lives at ingestion, valuation, quote publication, RFQ last-look, trade
validation, and persistence boundaries. The system carries latency stamps in every
message so later milestones can report hop percentiles and identify bottlenecks.

The inventory feedback loop is represented by `InventoryState` messages consumed by
pricing. Long inventory shifts bid and ask down through `inventory_skew`, attracting
sellers and discouraging more buys.

## M2 Pricing Core

The market-data service in `src/miniedge/marketdata` uses one global market factor
plus deterministic per-constituent beta and idiosyncratic volatility. Constituents
therefore move coherently without using any real feed. FX pairs are generated only
where a basket constituent currency differs from its ETF listing currency.

ETF tape prices are generated separately from exact iNAV. A factor-driven proxy
tracks the broad market, while an Ornstein-Uhlenbeck premium process creates a
mean-reverting ETF-vs-basket basis. The pricing engine compares this tape mid to
iNAV to produce `CREATE`, `REDEEM`, or `NONE` AP signals.

The iNAV calculator in `src/miniedge/pricing/inav.py` maintains latest constituent
state and a constituent-to-ETF index. On a constituent tick, it revalues only ETFs
that contain that ticker, which is the key low-latency design point under bursty
basket flow. Staleness is the age of the oldest contributing basket leg.

Quotes are built from named components in `src/miniedge/pricing/spread.py`:
base half-spread by liquidity tier, EWMA volatility multiplier, size factor, and
inventory skew. The engine persists the decomposed price-unit terms on each `Quote`
so the M6 Edge Board can explain why a market widened or shifted.

Fair value differs from iNAV by a bounded market-factor drift adjustment. This is
not a prediction engine; it is a modest stale-basket correction capped in config.

## M3 Execution Layer

The execution layer lives in `src/miniedge/amm`. `matching.py` implements one
limit order book per ETF with bids sorted descending, asks sorted ascending, and a
FIFO queue at every price level. Orders match by strict price-time priority. Fills
execute at the passive resting order's price, support partial fills on both sides,
and market orders walk levels until filled or the book is exhausted.

Modify is deliberately implemented as cancel plus new order through
`AMMQuotingService`. That is realistic: changing a quote loses time priority,
which is why desks care about cancel/replace latency and queue position.

`VenueSimulator` consumes desk and client orders, publishes `OrderEvent` lifecycle
messages, emits `BookSnapshot` depth, and creates `Trade` messages whenever a fill
involves a desk order. Trades are stamped with latest pricing fair value so the demo
can show immediate spread capture versus adverse selection.

The flow model in `flow.py` has two families. Noise agents submit mostly market
orders with no view and tend to pay the spread. Informed agents look ahead on the
synthetic market-factor path; when the expected move exceeds a threshold they buy
before rises or sell before falls. If they hit an old desk quote after fair value
moved, the desk's edge versus fair value is worse, which is the adverse-selection
story in miniature.

The AMM service subscribes to `pricing.quotes`, cancels old bid/ask orders, and
posts refreshed desk limits. It also pulls live orders when the quote validity
window expires or iNAV staleness breaches the configured threshold. Venue latency
is simulated with `amm.venue_latency_ms`, making stale-quote exposure visible.

## M4 RFQ + Booking

The RFQ gateway in `src/miniedge/rfq/gateway.py` is a FastAPI-friendly service with
an in-process quote store. The lifecycle is `QUOTED` until a client decision or
expiry; terminal states are `ACCEPTED`, `REJECTED`, `EXPIRED`, and
`LASTLOOK_REJECT`. On accept, the gateway rechecks current fair value against the
fair value captured at quote time. If the move is outside the configured tolerance,
no trade is emitted. This protects the desk from stale quote pick-off, but MiniEdge
keeps it symmetric and deterministic because real clients dislike asymmetric,
opaque last-look.

`src/miniedge/booking/validation.py` implements the ordered validation chain. Each
check is a small object with a `name` and `validate` method, so adding controls is
composition rather than editing a god function. The chain short-circuits on first
failure, which gives the blotter and support team a single primary rejection reason
and avoids doing downstream checks on already-invalid trades.

`src/miniedge/booking/store.py` applies `schema.sql` to SQLite using SQLAlchemy
Core. The schema has `trades`, `booking_exceptions`, and `hedge_instructions`.
Booked trades and rejected trades are both persisted with payload JSON and
correlation ids so M6 analytics and the Edge Board can query a single store.

`src/miniedge/booking/hedging.py` generates hedge instructions after successful
booking. The default basket hedge creates one constituent leg per ETF basket member,
opposite the desk's ETF risk. A futures-proxy mode is available in config and records
residual delta explicitly.

## M5 Risk + Feedback Loop

The Risk service in `src/miniedge/risk/service.py` consumes booked trades from
`booking.results` and joins them back to the original `Trade` cached from the
`trades` topic. It tolerates bus ordering by holding a pending booking result until
the trade arrives. Position keeping lives in `positions.py`: desk buys increase net
quantity, desk sells reduce it, VWAP updates when risk increases, and realised P&L
is crystallised when a trade reduces or flips the open position.

Inventory is published only when booked trades change position, not on every mark.
That avoids a quote/inventory echo loop. Pricing already consumed `InventoryState`
from M2, so M5 did not need a change to `pricing/spread.py`: a long desk publishes
positive `net_qty`, pricing's existing spread model computes positive
`inventory_skew`, and both bid and ask shift down. This attracts client sells,
discourages more buys, and helps pull the book back toward flat without widening
the quoted spread.

P&L attribution in `risk/pnl.py` is intentionally explicit. `spread_pnl` is the
edge captured at execution versus `fair_value_at_trade`. `adverse_selection_pnl`
is a delayed markout using the configured markout horizon; it is negative when fair
value moves against the desk after a fill. `inventory_pnl` is the residual
mark-to-market effect of holding the remaining position after spread and markout
terms. The terms reconcile to realised plus unrealised P&L with an explicit
`residual_pnl` field.

Desk aggregation emits `DeskRiskSnapshot` on `risk.desk`: total realised and
unrealised P&L, gross and net exposure, the ETF with the worst inventory
utilisation, and a simple `basket_risk` equal to ETF exposure projected onto the
synthetic market-factor beta. This is not a full risk model; it is an interviewable
single-factor exposure number that matches the market-data model.

The client simulator in `src/miniedge/clientsim/simulator.py` gives the platform
continuous deterministic load. It weights clients by tier, sizes RFQs as a fraction
of ETF ADV, calls the RFQ gateway directly in in-process mode, and accepts quotes
with a probability that falls as effective spread widens. It also coordinates
venue flow through the M3 `SyntheticFlowGenerator`, so the same run exercises RFQ,
AMM, booking, and risk.
