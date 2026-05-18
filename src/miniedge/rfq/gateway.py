"""RFQ gateway lifecycle and last-look logic."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from fastapi import FastAPI, HTTPException

from miniedge.bus import AbstractBus
from miniedge.bus.topics import RFQ_OUTCOMES, TRADES
from miniedge.common.latency import stamp_emitted
from miniedge.common.logging import get_logger
from miniedge.common.time import utc_now
from miniedge.pricing import PricingEngine
from miniedge.refdata import ReferenceData
from miniedge.rfq.store import RFQRecord, RFQStore
from miniedge.schemas import (
    RFQAction,
    RFQDecision,
    RFQOutcome,
    RFQRequest,
    RFQResponse,
    RFQStatus,
    Settings,
    Side,
    Trade,
    TradeChannel,
)


class RFQGateway:
    """Prices RFQs, manages lifecycle, performs last-look, and emits trades."""

    def __init__(
        self,
        bus: AbstractBus,
        pricing_engine: PricingEngine,
        refdata: ReferenceData,
        settings: Settings,
    ) -> None:
        self._bus = bus
        self._pricing = pricing_engine
        self._refdata = refdata
        self._settings = settings
        self._store = RFQStore()
        self._sequence = 0
        self._sweeper_task: asyncio.Task[None] | None = None
        self._logger = get_logger("miniedge.rfq", service="rfq")

    @property
    def store(self) -> RFQStore:
        """Expose RFQ state for tests, demos, and the future blotter."""
        return self._store

    async def start(self) -> None:
        """Start the expiry sweeper."""
        self._logger.info("rfq_starting")
        self._sweeper_task = asyncio.create_task(self._expiry_sweeper())

    async def stop(self) -> None:
        """Stop the expiry sweeper."""
        if self._sweeper_task is not None:
            self._sweeper_task.cancel()
            try:
                await self._sweeper_task
            except asyncio.CancelledError:
                pass
            self._sweeper_task = None
        self._logger.info("rfq_stopped")

    async def request_quote(self, request: RFQRequest) -> RFQResponse:
        """Validate client credit and price a new RFQ request."""
        try:
            client = self._refdata.get_client(request.client_id)
        except KeyError:
            response = self._rejected_response(request, "unknown client")
            self._store.add(RFQRecord(request=request, response=response, status=RFQStatus.REJECTED))
            return response
        if not client.active:
            response = self._rejected_response(request, "inactive client")
            self._store.add(RFQRecord(request=request, response=response, status=RFQStatus.REJECTED))
            return response
        try:
            price = self._pricing.price_rfq(request.etf, request.side, request.quantity, client.tier)
        except KeyError as exc:
            response = self._rejected_response(request, str(exc))
            self._store.add(RFQRecord(request=request, response=response, status=RFQStatus.REJECTED))
            return response
        if price.quoted_price * request.quantity > client.credit_limit:
            response = self._rejected_response(request, "client credit limit exceeded")
            self._store.add(RFQRecord(request=request, response=response, status=RFQStatus.REJECTED))
            return response
        response = RFQResponse(
            rfq_id=request.rfq_id,
            client_id=request.client_id,
            etf=request.etf,
            side=request.side,
            quantity=request.quantity,
            quoted_price=price.quoted_price,
            fair_value_at_quote=price.fair_value,
            status=RFQStatus.QUOTED,
            valid_until_ts=request.received_ts + timedelta(milliseconds=self._settings.rfq.validity_ms),
            quote_id=price.quote_id,
            quoted_at=request.received_ts,
            correlation_id=request.correlation_id,
            latency=(stamp_emitted("rfq.response", at=request.received_ts),),
        )
        self._store.add(RFQRecord(request=request, response=response, status=RFQStatus.QUOTED))
        return response

    async def decide(self, rfq_id: str, decision: RFQDecision) -> RFQOutcome:
        """Apply a client decision, including expiry and last-look checks."""
        record = self._store.get(rfq_id)
        if record is None:
            raise KeyError(f"unknown RFQ: {rfq_id}")
        if record.is_terminal:
            raise RuntimeError(f"RFQ already terminal: {rfq_id}")
        now = decision.decision_ts
        if record.response.valid_until_ts <= now:
            return await self._finalise(record, RFQStatus.EXPIRED, now=now)
        if decision.action is RFQAction.REJECT:
            return await self._finalise(record, RFQStatus.REJECTED, now=now)
        current_fair_value = self._pricing.fair_value(record.request.etf)
        tolerance = self._settings.rfq.last_look_tolerance_bps / 10_000.0
        move = abs(current_fair_value - record.response.fair_value_at_quote) / (
            record.response.fair_value_at_quote
        )
        record.fair_value_at_decision = current_fair_value
        if move > tolerance:
            return await self._finalise(
                record,
                RFQStatus.LASTLOOK_REJECT,
                now=now,
                fair_value_at_decision=current_fair_value,
            )
        trade = self._trade_from_record(record, current_fair_value, now)
        await self._bus.publish(TRADES, trade)
        return await self._finalise(
            record,
            RFQStatus.ACCEPTED,
            now=now,
            fair_value_at_decision=current_fair_value,
            trade_id=trade.trade_id,
        )

    async def expire_due_quotes(self) -> tuple[RFQOutcome, ...]:
        """Expire all live RFQs whose validity window has elapsed."""
        now = utc_now()
        outcomes: list[RFQOutcome] = []
        for record in self._store.expirable(now):
            outcomes.append(await self._finalise(record, RFQStatus.EXPIRED, now=now))
        return tuple(outcomes)

    def get(self, rfq_id: str) -> RFQRecord:
        """Return one RFQ record or raise a clear error."""
        record = self._store.get(rfq_id)
        if record is None:
            raise KeyError(f"unknown RFQ: {rfq_id}")
        return record

    async def _finalise(
        self,
        record: RFQRecord,
        status: RFQStatus,
        *,
        now: datetime,
        fair_value_at_decision: float | None = None,
        trade_id: str | None = None,
    ) -> RFQOutcome:
        record.status = status
        record.trade_id = trade_id
        if fair_value_at_decision is not None:
            record.fair_value_at_decision = fair_value_at_decision
        outcome = RFQOutcome(
            rfq_id=record.request.rfq_id,
            final_status=status,
            etf=record.request.etf,
            client_id=record.request.client_id,
            quoted_price=record.response.quoted_price,
            fair_value_at_quote=record.response.fair_value_at_quote,
            fair_value_at_decision=record.fair_value_at_decision,
            trade_id=trade_id,
            ts=now,
            correlation_id=record.request.correlation_id,
            latency=(stamp_emitted("rfq.outcome", at=now),),
        )
        await self._bus.publish(RFQ_OUTCOMES, outcome)
        return outcome

    def _trade_from_record(
        self, record: RFQRecord, current_fair_value: float, now: datetime
    ) -> Trade:
        self._sequence += 1
        desk_side = Side.SELL if record.request.side is Side.BUY else Side.BUY
        return Trade(
            trade_id=f"RFQ-TRD-{self._sequence:08d}",
            etf=record.request.etf,
            side=desk_side,
            quantity=record.request.quantity,
            price=record.response.quoted_price,
            currency=self._refdata.get_instrument(record.request.etf).listing_currency,
            channel=TradeChannel.RFQ,
            venue="RFQ",
            counterparty_agent_id=record.request.client_id,
            client_id=record.request.client_id,
            rfq_id=record.request.rfq_id,
            quote_id=record.response.quote_id,
            fair_value_at_trade=current_fair_value,
            ts=now,
            correlation_id=record.request.correlation_id,
            latency=(stamp_emitted("rfq.trade", at=now),),
        )

    def _rejected_response(self, request: RFQRequest, reason: str) -> RFQResponse:
        return RFQResponse(
            rfq_id=request.rfq_id,
            client_id=request.client_id,
            etf=request.etf,
            side=request.side,
            quantity=request.quantity,
            quoted_price=0.0,
            fair_value_at_quote=0.0,
            status=RFQStatus.REJECTED,
            reject_reason=reason,
            valid_until_ts=request.received_ts,
            quote_id=f"REJ-{request.rfq_id}",
            quoted_at=request.received_ts,
            correlation_id=request.correlation_id,
        )

    async def _expiry_sweeper(self) -> None:
        interval = self._settings.rfq.timeout_scan_ms / 1_000.0
        while True:
            await asyncio.sleep(interval)
            await self.expire_due_quotes()


def create_app(gateway: RFQGateway) -> FastAPI:
    """Create a uvicorn-runnable FastAPI app for the RFQ gateway."""
    app = FastAPI(title="MiniEdge RFQ Gateway")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/rfq", response_model=RFQResponse)
    async def post_rfq(request: RFQRequest) -> RFQResponse:
        return await gateway.request_quote(request)

    @app.post("/rfq/{rfq_id}/decision", response_model=RFQOutcome)
    async def post_decision(rfq_id: str, decision: RFQDecision) -> RFQOutcome:
        try:
            return await gateway.decide(rfq_id, decision)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/rfq/{rfq_id}")
    async def get_rfq(rfq_id: str) -> dict[str, object]:
        try:
            record = gateway.get(rfq_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {
            "request": record.request,
            "response": record.response,
            "status": record.status,
            "trade_id": record.trade_id,
        }

    @app.get("/rfq/{rfq_id}/fix")
    async def get_fix_lite(rfq_id: str) -> dict[str, str]:
        try:
            record = gateway.get(rfq_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {
            "request": record.request.to_fix_lite(),
            "response": record.response.to_fix_lite(),
        }

    return app
