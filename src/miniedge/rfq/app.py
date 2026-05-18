"""Uvicorn entry point for the RFQ Gateway.

Production-style wiring is provided by demos and tests because they own the in-process
bus and pricing engine. This module exists so `uvicorn miniedge.rfq.app:app` imports
cleanly and documents the FastAPI surface.
"""

from fastapi import FastAPI

app = FastAPI(title="MiniEdge RFQ Gateway")


@app.get("/health")
async def health() -> dict[str, str]:
    """Return process health for container orchestration."""
    return {"status": "unwired", "detail": "use create_app(gateway) for full service wiring"}
