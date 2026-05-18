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
