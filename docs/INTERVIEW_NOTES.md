# MiniEdge Interview Notes

## Architecture & Messaging

1. **Why one shared schemas package?**
   It prevents producer/consumer drift. Every service imports the same pydantic contracts from `src/miniedge/schemas`.

2. **Why both Redis and in-process buses?**
   Redis mirrors service deployment; `InProcessBus` gives deterministic debugging, tests, and scenario replay.

3. **How is a workflow traced?**
   Messages carry `correlation_id` and latency stamps from tick/RFQ through quote, trade, booking, hedge, risk, and report.

4. **Why is RFQ request/response while the rest is pub/sub?**
   Clients need synchronous quote lifecycle answers; market data, quotes, trades, booking, and risk are naturally streaming events.

## Pricing & iNAV

5. **How do you keep iNAV fresh under bursty constituent flow?**
   `INAVCalculator` keeps latest prices and a constituent-to-ETF index, so one tick revalues only impacted ETFs.

6. **Why can fair value differ from iNAV?**
   iNAV is exact latest basket valuation; fair value adds a capped market-factor stale-basket correction, not a forecast.

7. **What is in the spread model?**
   Base spread by liquidity tier, EWMA volatility multiplier, size factor, and inventory skew, all decomposed on `Quote`.

8. **How do creation/redemption signals work?**
   ETF tape premium/discount versus iNAV is compared with AP fees and basket execution cost; edge beyond cost emits `CREATE` or `REDEEM`.

## Execution & Microstructure

9. **How is price-time priority implemented?**
   `LimitOrderBook` keeps sorted price levels and FIFO queues. Marketable orders match best price first and fills occur at passive price.

10. **Why does modify lose queue position?**
    AMM quote refresh is cancel plus new order, matching real queue-priority behaviour for meaningful changes.

11. **How does informed flow hurt the desk?**
    Informed agents look ahead on the synthetic factor path, hitting/lifting stale quotes before fair value moves through them.

12. **How are stale quotes prevented?**
    `AMMQuotingService` cancel-replaces old orders and pulls orders when quote validity or iNAV staleness breaches thresholds.

## RFQ & Booking

13. **How is RFQ pricing different from AMM pricing?**
    RFQs add size impact and client-tier multipliers to the current fair-value snapshot, then enforce short validity and last-look.

14. **What does last-look protect against, and why is it sensitive?**
    It rejects acceptances after fair value moves beyond tolerance. Clients dislike opaque asymmetric last-look, so MiniEdge makes it deterministic and tolerance-based.

15. **How does the validation chain stay extensible?**
    Each check is a small object returning `ValidationResult`; the chain is ordered composition, not a monolithic function.

16. **Why short-circuit on first validation failure?**
    It gives operations a single primary exception reason and avoids noisy downstream failures on already-invalid trades.

17. **Why SQLAlchemy Core?**
    Booking is explicit event persistence. Core keeps inserts and schema visible without ORM lifecycle magic.

## Risk & Feedback

18. **How does inventory skew close the loop?**
    Booking confirms trades, Risk publishes `InventoryState`, and Pricing already consumes it to shift bid/ask toward inventory reduction.

19. **Why does skew shift rather than widen?**
    Inventory is directional pressure. A long book shifts both sides down; spread width is reserved for uncertainty and liquidity.

20. **How does VWAP P&L handle flips?**
    Closed quantity realises against old VWAP; residual quantity in the new direction is rebased at the flip trade price.

21. **How is P&L attributed?**
    `spread_pnl` is execution edge, `adverse_selection_pnl` is delayed markout, and `inventory_pnl` is residual mark-to-market.

22. **Why does Risk, not AMM, own positions?**
    AMM owns quote lifecycle. Risk consumes booked trades from both AMM and RFQ, so position state reflects validated executions.

## Analytics & Observability

23. **What does the EOD report prove?**
    It records scenario, seed, trades, capture rate, channel split, markout, inventory, P&L attribution, latency, and AP signals.

24. **How does replay determinism work?**
    The harness writes `events.jsonl`; replay rebuilds the same `EODReport` from that log with identical trades and P&L.

25. **What does the Edge Board show?**
    AMM quotes, spread terms, venue depth, RFQ pipeline, trade blotter, positions, P&L attribution, creation/redemption, and latency.

26. **Where would you profile first?**
    Tick-to-quote and order-to-fill: `pricing/inav.py` for basket valuation and `amm/matching.py` for matching.

## If I Had More Than 12 Hours

- Build the full multi-process Redis deployment for every service, not just the in-process harness and Docker smoke setup.
- Move the iNAV and matching hot loops to C++ via `pybind11` after profiling proves they dominate latency.
- Add multi-venue smart routing with venue-specific latency and fill quality.
- Add a kill-switch/circuit-breaker that pulls all quotes on loss, stale basket, or data-quality breaches.
- Extend risk from simple factor exposure to full constituent, FX, sector, and scenario Greeks.
- Add Prometheus metrics and a proper service supervisor for production-style observability.
