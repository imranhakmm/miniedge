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
