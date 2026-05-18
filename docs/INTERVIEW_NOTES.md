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
