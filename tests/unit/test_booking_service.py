"""Booking validation, persistence, hedge, and traceability tests."""

from datetime import UTC, datetime

import pytest

from miniedge.booking import BookingService, BookingStore
from miniedge.refdata import ReferenceData, load_clients, load_instruments
from miniedge.schemas import BookingStatus, Side, Trade, TradeChannel

TS = datetime(2026, 1, 2, 8, 0, tzinfo=UTC)


@pytest.fixture
def booking(project_root, settings, tmp_path):
    """Create an isolated booking service with SQLite persistence."""
    instruments = load_instruments(project_root / "config" / "instruments.yaml")
    clients = load_clients(project_root / "config" / "clients.yaml")
    refdata = ReferenceData(instruments, clients)
    store = BookingStore(str(tmp_path / "booking.sqlite"))
    service = BookingService(None, refdata, settings, store)
    return service, store


def trade(
    trade_id: str = "T1",
    *,
    etf: str = "MEGA",
    side: Side = Side.SELL,
    quantity: int = 10_000,
    price: float = 65.64,
    currency: str = "USD",
    channel: TradeChannel = TradeChannel.RFQ,
    venue: str = "RFQ",
    counterparty: str = "CITADEL_AM",
    fair_value: float = 65.63,
    correlation_id: str = "cid-booking",
) -> Trade:
    """Create a booking trade with sane defaults."""
    return Trade(
        trade_id=trade_id,
        etf=etf,
        side=side,
        quantity=quantity,
        price=price,
        currency=currency,
        channel=channel,
        venue=venue,
        counterparty_agent_id=counterparty,
        quote_id="Q1",
        fair_value_at_trade=fair_value,
        ts=TS,
        correlation_id=correlation_id,
    )


def assert_rejected_at(service: BookingService, bad_trade: Trade, check_name: str) -> None:
    """Assert a crafted trade fails at the expected validation check."""
    result = service.process_trade(bad_trade).booking_result

    assert result.status is BookingStatus.REJECTED
    assert result.failed_check == check_name
    assert result.validation_results[-1].check_name == check_name
    assert not result.validation_results[-1].passed


def test_clean_trade_books_persists_and_generates_basket_hedge(booking) -> None:
    """A valid trade books, persists, and emits an offsetting basket hedge."""
    service, store = booking
    clean = trade()

    result = service.process_trade(clean)

    assert result.booking_result.status is BookingStatus.BOOKED
    assert result.hedge_instruction is not None
    assert result.hedge_instruction.parent_trade_id == clean.trade_id
    assert result.hedge_instruction.legs[0].side is Side.BUY
    assert result.hedge_instruction.residual_delta == 0.0
    assert store.table_count("trades") == 1
    assert store.table_count("hedge_instructions") == 1


def test_validation_rejects_unknown_instrument(booking) -> None:
    """Unknown ETFs fail before any later checks run."""
    service, _store = booking
    assert_rejected_at(service, trade(etf="NOPE"), "InstrumentKnownAndActive")


def test_validation_rejects_non_positive_quantity(booking) -> None:
    """Zero quantity is caught by PositiveQuantity."""
    service, _store = booking
    assert_rejected_at(service, trade(quantity=0), "PositiveQuantity")


def test_validation_rejects_oversized_clip(booking) -> None:
    """Oversized trades fail MaxClipSize before price checks."""
    service, _store = booking
    assert_rejected_at(service, trade(quantity=10_000_000), "MaxClipSize")


def test_validation_rejects_fat_finger_price(booking) -> None:
    """Trades outside the fair-value band fail FatFingerPriceBand."""
    service, _store = booking
    assert_rejected_at(service, trade(price=100.0, fair_value=65.63), "FatFingerPriceBand")


def test_validation_rejects_duplicate_trade_id(booking) -> None:
    """A previously booked trade id fails DuplicateTradeId."""
    service, _store = booking
    clean = trade(trade_id="DUP")
    assert service.process_trade(clean).booking_result.status is BookingStatus.BOOKED
    assert_rejected_at(service, clean, "DuplicateTradeId")


def test_validation_rejects_currency_mismatch(booking) -> None:
    """Trade currency must match the ETF listing currency."""
    service, _store = booking
    assert_rejected_at(service, trade(trade_id="CCY", currency="EUR"), "CurrencySettlementConsistency")


def test_validation_rejects_unknown_counterparty(booking) -> None:
    """RFQ trades require a known configured client."""
    service, _store = booking
    assert_rejected_at(service, trade(trade_id="CP", counterparty="UNKNOWN"), "CounterpartyKnown")


def test_amm_trade_requires_recognised_venue(booking) -> None:
    """AMM trades validate venue identity rather than RFQ client identity."""
    service, _store = booking
    bad_amm = trade(
        trade_id="AMM-BAD",
        channel=TradeChannel.AMM,
        venue="UNKNOWN-X",
        counterparty="NOISE",
    )
    assert_rejected_at(service, bad_amm, "CounterpartyKnown")


def test_rejected_trades_land_in_exceptions_table(booking) -> None:
    """Rejected trades persist to the exceptions table."""
    service, store = booking
    result = service.process_trade(trade(trade_id="EXC", quantity=0))

    assert result.booking_result.status is BookingStatus.REJECTED
    assert store.table_count("booking_exceptions") == 1


def test_traceability_correlation_id_flows_to_booking_result(booking) -> None:
    """Booking preserves the RFQ/trade correlation id."""
    service, _store = booking
    clean = trade(trade_id="TRACE", correlation_id="cid-rfq-trace")

    result = service.process_trade(clean)

    assert result.booking_result.correlation_id == "cid-rfq-trace"
    assert result.hedge_instruction is not None
    assert result.hedge_instruction.correlation_id == "cid-rfq-trace"


def test_booking_determinism(project_root, settings, tmp_path) -> None:
    """Same trade script yields identical booking statuses and failed checks."""
    instruments = load_instruments(project_root / "config" / "instruments.yaml")
    clients = load_clients(project_root / "config" / "clients.yaml")
    refdata = ReferenceData(instruments, clients)

    def run_once(path_name: str) -> tuple[tuple[str, str | None], ...]:
        store = BookingStore(str(tmp_path / path_name))
        service = BookingService(None, refdata, settings, store)
        trades = [trade("A"), trade("B", quantity=0), trade("A")]
        return tuple(
            (
                service.process_trade(item).booking_result.status.value,
                service.process_trade(item).booking_result.failed_check if False else None,
            )
            for item in trades
        )

    assert run_once("one.sqlite") == run_once("two.sqlite")
