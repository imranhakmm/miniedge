# MiniEdge Interview Notes

1. **Why put schemas in one shared package?**  
   To avoid message drift between services. Every producer and consumer validates the same versioned contract.

2. **Why support both Redis and in-process buses?**  
   Redis mirrors multi-process deployment. The in-process bus makes deterministic debugging and scenario tests fast.

3. **How is an RFQ traced end to end?**  
   Every schema has a `correlation_id`, and each hop appends latency timestamps.

4. **Why pydantic v2 for messages and config?**  
   It gives typed validation at the boundaries, which is exactly where trading systems fail expensively.

5. **Why not put service-specific models inside each service?**  
   That creates accidental forks of the trade contract. A shared schema package keeps the platform honest.

6. **How does the validation chain stay extensible?**  
   Each check will be a small object returning a pass/fail result; adding a control is composition, not surgery.

7. **Why SQLAlchemy Core instead of ORM?**  
   Booking is event-like and explicit SQL keeps schema, inserts, and migrations transparent.

8. **Where does latency matter most?**  
   Tick ingestion to quote refresh, RFQ quote to decision, and trade receipt to booking result.

9. **How would you keep iNAV fresh under bursty flow?**  
   Maintain latest constituent state in memory, revalue impacted ETFs incrementally, and mark staleness by constituent.

10. **How do you prevent a stale quote being lifted?**  
    Carry validity windows and staleness metrics, then pull or widen quotes when thresholds breach.

11. **What does inventory skew do?**  
    It shifts both sides of a quote to lean the book back toward flat without simply widening every market.

12. **Where would C++ help?**  
    The basket revaluation hot loop and possibly venue matching, after Python profiling proves they dominate latency.

13. **Why deterministic synthetic data?**  
    It makes demonstrations, regressions, and interview explanations reproducible without licensed feeds.

14. **How do you handle client-specific RFQ pricing?**  
    Client tier and credit data are loaded from typed config and applied in the RFQ pricing path.

15. **What is the value of FIX-lite rendering?**  
    It connects the simulator to real street workflows while staying simple and inspectable.

16. **How does MiniEdge keep iNAV fresh under bursty constituent flow?**
    `INAVCalculator` builds a constituent-to-ETF index, so a tick in `MGA1` only revalues ETFs that actually hold `MGA1`; it does not rescan the universe.

17. **Why can fair value differ from iNAV?**
    iNAV is the exact latest basket valuation, but some legs can be stale. The fair-value model applies a capped market-factor drift adjustment as a freshness correction, not a directional forecast.

18. **How does the spread decomposition help the desk?**
    Each quote carries base spread, volatility, size, and inventory terms, so a trader can explain whether the market is wider because the ETF is illiquid, vol moved, size is large, or inventory is skewing the quote.

19. **Why model ETF tape premium with an OU process?**
    ETF prices usually track basket value but can trade rich or cheap temporarily. A mean-reverting OU premium creates realistic synthetic dislocations without letting the tape drift permanently away from iNAV.

20. **How are AP creation/redemption economics represented?**
    `compute_creation_redemption_signal` compares ETF tape mid to iNAV in basis points, subtracts AP fees plus basket execution cost, and emits `CREATE`, `REDEEM`, or `NONE` with estimated edge.

21. **How is price-time priority implemented?**
    `LimitOrderBook` keeps sorted bid/ask price levels and a FIFO deque per level. The best price matches first, and equal-price orders fill in arrival sequence.

22. **Why does modify lose queue position?**
    The AMM service implements quote refresh as cancel plus new order. That is how many venues treat meaningful amendments, so a refreshed quote gives up its old FIFO priority.

23. **How does the desk lose to informed flow?**
    `SyntheticFlowGenerator` can look ahead on the synthetic factor path. If fair value has moved before the desk cancel lands, informed market orders can hit a stale bid or lift a stale ask, producing worse edge versus fair value.

24. **How do cancel-replace and stale pulls protect the desk?**
    `AMMQuotingService` cancels old bid/ask orders before posting new ones and runs a stale-quote puller that removes resting orders once validity expires or staleness is excessive.

25. **Why does the AMM service hold no positions?**
    It owns quote lifecycle only. Trades are emitted by the venue, then later Booking and Risk will validate, persist, aggregate inventory, and feed skew back into pricing.

26. **Where does venue latency bite?**
    `VenueSimulator` delays order and cancel application by `amm.venue_latency_ms`. In that gap, fast flow can interact with a quote the AMM intended to cancel.

27. **How is RFQ pricing different from AMM pricing?**
    RFQs call the pricing engine's synchronous `price_rfq`, which adds size impact and client-tier multipliers. AMM quotes are continuous venue quotes with default clip size and inventory skew.

28. **What does last-look protect against, and why is it controversial?**
    It protects the desk from a client accepting a stale quote after fair value moved. Clients dislike asymmetric last-look, so MiniEdge uses a transparent tolerance and applies it mechanically inside a short validity window.

29. **How does the validation chain stay extensible?**
    Each check in `booking/validation.py` is an independent object returning `ValidationResult`. The chain is just ordered composition, so new controls can be inserted without rewriting existing checks.

30. **Why short-circuit validation on first failure?**
    The first failure gives operations a clear primary reason, avoids misleading downstream checks, and mirrors how booking exception queues are usually triaged.

31. **Why SQLAlchemy Core for booking persistence?**
    Booking is explicit event persistence, not object navigation. SQLAlchemy Core keeps inserts and schema intent visible while avoiding ORM lifecycle magic.

32. **Basket hedge or futures proxy?**
    Basket hedging offsets ETF risk with one constituent leg per basket member and minimal residual delta. Futures proxy is simpler and cheaper operationally but leaves basis/residual risk.

33. **How is an RFQ traced end to end?**
    The `correlation_id` flows from `RFQRequest` to `RFQResponse`, `RFQDecision`, `RFQOutcome`, RFQ `Trade`, `BookingResult`, and `HedgeInstruction`.

34. **How does the inventory feedback loop close?**
    Booking emits `BOOKED`, Risk updates net position and publishes `InventoryState` on `risk.inventory`, and the M2 pricing engine already consumes that topic to refresh quotes with inventory skew.

35. **Why does skew shift rather than widen the quote?**
    Inventory is directional risk, not general uncertainty. A long desk shifts both bid and ask down to encourage sells and discourage buys while leaving `half_spread` unchanged.

36. **How does MiniEdge split P&L?**
    `spread_pnl` captures execution edge versus fair value, `adverse_selection_pnl` captures delayed markout after the fill, and `inventory_pnl` carries the residual mark-to-market from holding open risk.

37. **What happens to VWAP and realised P&L on a position flip?**
    `PositionKeeper` realises P&L on the closed quantity against the old VWAP, then rebases VWAP to the flip trade price for the residual position in the new direction.

38. **What does `basket_risk` capture?**
    It projects ETF notional exposure onto the synthetic market-factor beta used by market data. It is a simple factor-risk proxy, not a replacement for full constituent, FX, and sector risk.

39. **How does the client simulator model price sensitivity?**
    It computes effective spread versus fair value and uses a deterministic probability curve where wider spreads win fewer RFQs. Tier-1 clients are slightly more discerning.

40. **Why does Risk, not AMM, own positions?**
    AMM owns quote lifecycle and venue interaction. Risk consumes only booked trades, so positions reflect validated, persisted executions from both AMM and RFQ channels.

41. **What bus-ordering issue did M5 handle?**
    `RiskService` may see a booking result before its matching trade cache entry. It stores pending booked results and processes them when the trade arrives, avoiding a brittle topic-order assumption.
