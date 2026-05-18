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
