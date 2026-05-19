# MiniEdge Learning Map

| BNPP responsibility / skill | MiniEdge evidence |
| --- | --- |
| Platform development and engineering | Shared package layout in `src/miniedge`, typed contracts in `src/miniedge/schemas`, Makefile/pyproject quality gates, deterministic scenario artifacts in `src/miniedge/harness/runner.py`. |
| AMM pricing workflows | iNAV/fair-value/spread engine in `src/miniedge/pricing/engine.py`, spread decomposition in `src/miniedge/pricing/spread.py`, AMM quote lifecycle in `src/miniedge/amm/service.py`. |
| RFQ pricing workflows | Synchronous RFQ pricing in `src/miniedge/pricing/engine.py`, client-tier and size-aware gateway lifecycle in `src/miniedge/rfq/gateway.py`, price-sensitive clients in `src/miniedge/clientsim/simulator.py`. |
| Distributed / client-server architecture | `AbstractBus`, `InProcessBus`, and `RedisBus` in `src/miniedge/bus`; FastAPI app factory in `src/miniedge/rfq/gateway.py`; Docker smoke setup in `docker-compose.yml`. |
| Trading workflow and system design | Venue matching in `src/miniedge/amm/matching.py`, trade emission in `src/miniedge/amm/venue.py`, booking orchestration in `src/miniedge/booking/service.py`, risk feedback in `src/miniedge/risk/service.py`. |
| Blotter, booking, validation chain | Ordered checks in `src/miniedge/booking/validation.py`, SQLite store in `src/miniedge/booking/store.py`, Edge Board trade blotter helpers in `ui/blotter_app.py`. |
| ETF Edge Board / desk UI | Streamlit panels in `ui/blotter_app.py` consume `edge_state.json` from the scenario harness and display AMM board, RFQs, trades, positions, P&L attribution, AP signals, and latency. |
| Agile delivery with traders and quants | Milestone commits M1-M6 each deliver a demonstrable vertical slice; scenarios in `src/miniedge/harness/scenarios.py` encode observable trading hypotheses. |
| Reusable frameworks and libraries | Config/refdata loaders in `src/miniedge/refdata`, pydantic settings in `src/miniedge/schemas/config.py`, composable validation checks, position keeper in `src/miniedge/risk/positions.py`, analytics builder in `src/miniedge/analytics/reporting.py`. |
| Observability and performance tooling | Structured logging in `src/miniedge/common/logging.py`, correlation IDs and latency stamps in `src/miniedge/schemas/base.py`, latency reports in `src/miniedge/analytics/reporting.py`. |
| Advanced Python | Async services throughout `pricing`, `amm`, `rfq`, `booking`, `risk`, typed pydantic models, SQLAlchemy Core, polars transforms, deterministic numpy generators. |
| SQL and analytics | SQLAlchemy Core booking persistence in `src/miniedge/booking/store.py`, schema migration in `src/miniedge/booking/schema.sql`, DuckDB EOD store in `src/miniedge/analytics/reporting.py`. |
| ETF product knowledge | Creation-unit baskets in `config/instruments.yaml`, iNAV/FX valuation in `src/miniedge/pricing/inav.py`, AP economics in `src/miniedge/pricing/signals.py`, basket hedge generation in `src/miniedge/booking/hedging.py`. |
| Risk and inventory management | VWAP realised/unrealised P&L in `src/miniedge/risk/positions.py`, P&L attribution in `src/miniedge/risk/pnl.py`, inventory skew feedback in `src/miniedge/risk/service.py` and existing pricing subscription. |
| C++ desirable / low-latency judgement | Python implementation keeps hot loops isolated in `src/miniedge/pricing/inav.py` and `src/miniedge/amm/matching.py`, making them clear candidates for future `pybind11` acceleration after profiling. |
