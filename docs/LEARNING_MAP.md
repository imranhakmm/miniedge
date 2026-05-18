# MiniEdge Learning Map

| Interview responsibility | MiniEdge evidence |
| --- | --- |
| Platform development and engineering | Shared contracts in `src/miniedge/schemas`, bus abstractions in `src/miniedge/bus`, and typed config/refdata loading in `src/miniedge/refdata`. |
| AMM and RFQ pricing workflows | `src/miniedge/pricing/engine.py` emits executable quotes and RFQ prices; `src/miniedge/amm/service.py` posts AMM quotes; `src/miniedge/rfq/gateway.py` manages quote/decision/last-look workflow; `src/miniedge/clientsim/simulator.py` drives price-sensitive RFQ demand. |
| Distributed/client-server architecture | Redis pub/sub and in-process bus implementations share the `AbstractBus` contract. FastAPI RFQ endpoints live in `src/miniedge/rfq/gateway.py`, while risk, booking, pricing, and AMM coordinate through bus topics. |
| Trading workflow and system design | `src/miniedge/amm/matching.py` implements venue execution; `src/miniedge/booking/validation.py` and `src/miniedge/booking/service.py` implement booking controls; `src/miniedge/risk/service.py` closes the booked-trade-to-inventory feedback loop. |
| ETF Blotter / Edge Board | `ui/blotter_app.py` is reserved for the Streamlit board and will read the same schema contracts. |
| Agile delivery with traders/quants | Milestone structure keeps each vertical slice demonstrable and testable. |
| Reusable frameworks | Refdata repositories, settings models, latency helpers, bus abstractions, the composable validation chain, `src/miniedge/risk/positions.py`, and `src/miniedge/clientsim/simulator.py` are service-neutral building blocks. |
| Observability | `src/miniedge/common/logging.py`, correlation IDs, and latency stamps provide traceable JSON logs and per-hop timing. |
