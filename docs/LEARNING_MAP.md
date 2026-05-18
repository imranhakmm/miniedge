# MiniEdge Learning Map

| Interview responsibility | MiniEdge evidence |
| --- | --- |
| Platform development and engineering | Shared contracts in `src/miniedge/schemas`, bus abstractions in `src/miniedge/bus`, and typed config/refdata loading in `src/miniedge/refdata`. |
| AMM and RFQ pricing workflows | Pricing, AMM, and RFQ services will build on the `Quote`, `RFQRequest`, `RFQResponse`, and `Trade` schemas defined in M1. |
| Distributed/client-server architecture | Redis pub/sub and in-process bus implementations share the `AbstractBus` contract. FastAPI services arrive in later milestones. |
| Trading workflow and system design | Schemas model ticks, iNAV, quotes, RFQ decisions, trades, booking results, hedge instructions, and inventory states. |
| ETF Blotter / Edge Board | `ui/blotter_app.py` is reserved for the Streamlit board and will read the same schema contracts. |
| Agile delivery with traders/quants | Milestone structure keeps each vertical slice demonstrable and testable. |
| Reusable frameworks | Refdata repositories, settings models, latency helpers, and bus abstractions are service-neutral. |
| Observability | `src/miniedge/common/logging.py`, correlation IDs, and latency stamps provide traceable JSON logs and per-hop timing. |
