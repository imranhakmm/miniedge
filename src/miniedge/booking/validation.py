"""Composable booking validation chain."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from miniedge.refdata import ReferenceData
from miniedge.schemas import Settings, Trade, TradeChannel, ValidationResult


@dataclass
class ValidationContext:
    """Shared dependencies used by independent validation checks."""

    refdata: ReferenceData
    settings: Settings
    seen_trade_ids: set[str]
    latest_fair_values: dict[str, float]


class ValidationCheck(Protocol):
    """Interface implemented by every booking validation check."""

    name: str

    def validate(self, trade: Trade, context: ValidationContext) -> ValidationResult:
        """Validate one trade against the supplied context."""


class InstrumentKnownAndActive:
    """Ensure the ETF exists and is active in reference data."""

    name = "InstrumentKnownAndActive"

    def validate(self, trade: Trade, context: ValidationContext) -> ValidationResult:
        try:
            instrument = context.refdata.get_instrument(trade.etf)
        except KeyError:
            return ValidationResult(check_name=self.name, passed=False, reason="unknown instrument")
        if not instrument.active:
            return ValidationResult(check_name=self.name, passed=False, reason="inactive instrument")
        return ValidationResult(check_name=self.name, passed=True)


class PositiveQuantity:
    """Ensure a booked trade has positive quantity."""

    name = "PositiveQuantity"

    def validate(self, trade: Trade, context: ValidationContext) -> ValidationResult:
        if trade.quantity <= 0:
            return ValidationResult(check_name=self.name, passed=False, reason="quantity must be > 0")
        return ValidationResult(check_name=self.name, passed=True)


class MaxClipSize:
    """Ensure the ETF clip is inside the configured booking limit."""

    name = "MaxClipSize"

    def validate(self, trade: Trade, context: ValidationContext) -> ValidationResult:
        instrument = context.refdata.get_instrument(trade.etf)
        tier_limit = context.settings.booking.max_clip_size_by_tier[instrument.liquidity_tier]
        limit = min(instrument.max_clip_size, tier_limit)
        if trade.quantity > limit:
            return ValidationResult(
                check_name=self.name,
                passed=False,
                reason=f"quantity {trade.quantity} exceeds max clip {limit}",
            )
        return ValidationResult(check_name=self.name, passed=True)


class FatFingerPriceBand:
    """Ensure trade price is close to the latest fair value/iNAV mark."""

    name = "FatFingerPriceBand"

    def validate(self, trade: Trade, context: ValidationContext) -> ValidationResult:
        fair_value = context.latest_fair_values.get(trade.etf, trade.fair_value_at_trade)
        band = context.settings.booking.price_band_bps / 10_000.0
        if fair_value <= 0:
            return ValidationResult(check_name=self.name, passed=False, reason="missing fair value")
        move = abs(trade.price - fair_value) / fair_value
        if move > band:
            return ValidationResult(
                check_name=self.name,
                passed=False,
                reason=f"price outside {context.settings.booking.price_band_bps:.1f} bps band",
            )
        return ValidationResult(check_name=self.name, passed=True)


class DuplicateTradeId:
    """Ensure a trade id has not already been booked or processed."""

    name = "DuplicateTradeId"

    def validate(self, trade: Trade, context: ValidationContext) -> ValidationResult:
        if trade.trade_id in context.seen_trade_ids:
            return ValidationResult(check_name=self.name, passed=False, reason="duplicate trade id")
        return ValidationResult(check_name=self.name, passed=True)


class CurrencySettlementConsistency:
    """Ensure trade currency agrees with the ETF listing currency."""

    name = "CurrencySettlementConsistency"

    def validate(self, trade: Trade, context: ValidationContext) -> ValidationResult:
        instrument = context.refdata.get_instrument(trade.etf)
        if trade.currency != instrument.listing_currency:
            return ValidationResult(
                check_name=self.name,
                passed=False,
                reason=f"currency {trade.currency} does not match {instrument.listing_currency}",
            )
        if trade.currency not in context.settings.booking.settlement_currencies:
            return ValidationResult(check_name=self.name, passed=False, reason="unsupported settlement currency")
        return ValidationResult(check_name=self.name, passed=True)


class CounterpartyKnown:
    """Ensure RFQ client or AMM venue counterparty context is known."""

    name = "CounterpartyKnown"

    def validate(self, trade: Trade, context: ValidationContext) -> ValidationResult:
        if trade.channel is TradeChannel.RFQ:
            client_id = trade.counterparty_agent_id or trade.client_id
            if client_id is None:
                return ValidationResult(check_name=self.name, passed=False, reason="missing RFQ client")
            try:
                context.refdata.get_client(client_id)
            except KeyError:
                return ValidationResult(check_name=self.name, passed=False, reason="unknown RFQ client")
        else:
            if trade.venue not in context.settings.booking.recognised_venues:
                return ValidationResult(check_name=self.name, passed=False, reason="unknown venue")
        return ValidationResult(check_name=self.name, passed=True)


class ValidationChain:
    """Ordered short-circuiting booking validation chain."""

    def __init__(self, checks: tuple[ValidationCheck, ...] | None = None) -> None:
        self._checks = checks or (
            InstrumentKnownAndActive(),
            PositiveQuantity(),
            MaxClipSize(),
            FatFingerPriceBand(),
            DuplicateTradeId(),
            CurrencySettlementConsistency(),
            CounterpartyKnown(),
        )

    @property
    def checks(self) -> tuple[ValidationCheck, ...]:
        """Return configured checks in execution order."""
        return self._checks

    def validate(self, trade: Trade, context: ValidationContext) -> tuple[ValidationResult, ...]:
        """Run checks in order and stop at the first rejection."""
        results: list[ValidationResult] = []
        for check in self._checks:
            result = check.validate(trade, context)
            results.append(result)
            if not result.passed:
                break
        return tuple(results)
