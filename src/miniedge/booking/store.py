"""SQLite trade store for booked trades, exceptions, and hedges."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from miniedge.schemas import HedgeInstruction, Trade

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


class BookingStore:
    """SQLAlchemy Core wrapper around the MiniEdge booking SQLite schema."""

    def __init__(self, sqlite_path: str) -> None:
        self.path = Path(sqlite_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._engine = create_engine(f"sqlite:///{self.path}", future=True)
        self.setup()

    @property
    def engine(self) -> Engine:
        """Return the underlying SQLAlchemy engine for reports/tests."""
        return self._engine

    def setup(self) -> None:
        """Apply the idempotent versioned schema."""
        sql = SCHEMA_PATH.read_text(encoding="utf-8")
        with self._engine.begin() as connection:
            for statement in sql.split(";"):
                if statement.strip():
                    connection.exec_driver_sql(statement)

    def trade_exists(self, trade_id: str) -> bool:
        """Return whether a trade id has already been booked."""
        with self._engine.begin() as connection:
            count = connection.execute(
                text("SELECT COUNT(*) FROM trades WHERE trade_id = :trade_id"),
                {"trade_id": trade_id},
            ).scalar_one()
        return bool(count)

    def insert_trade(self, trade: Trade) -> None:
        """Persist a validated booked trade."""
        with self._engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO trades (
                        trade_id, etf, side, quantity, price, currency, channel, venue,
                        counterparty_agent_id, quote_id, rfq_id, fair_value_at_trade,
                        ts, correlation_id, payload_json
                    )
                    VALUES (
                        :trade_id, :etf, :side, :quantity, :price, :currency, :channel, :venue,
                        :counterparty_agent_id, :quote_id, :rfq_id, :fair_value_at_trade,
                        :ts, :correlation_id, :payload_json
                    )
                    """
                ),
                {
                    "trade_id": trade.trade_id,
                    "etf": trade.etf,
                    "side": trade.side.value,
                    "quantity": trade.quantity,
                    "price": trade.price,
                    "currency": trade.currency,
                    "channel": trade.channel.value,
                    "venue": trade.venue,
                    "counterparty_agent_id": trade.counterparty_agent_id,
                    "quote_id": trade.quote_id,
                    "rfq_id": trade.rfq_id,
                    "fair_value_at_trade": trade.fair_value_at_trade,
                    "ts": trade.ts.isoformat(),
                    "correlation_id": trade.correlation_id,
                    "payload_json": trade.model_dump_json(),
                },
            )

    def insert_exception(
        self,
        *,
        trade: Trade,
        failed_check: str,
        reason: str,
        payload_json: str,
    ) -> None:
        """Persist a rejected trade and validation context."""
        with self._engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO booking_exceptions (
                        trade_id, etf, failed_check, reason, ts, correlation_id, payload_json
                    )
                    VALUES (
                        :trade_id, :etf, :failed_check, :reason, :ts, :correlation_id, :payload_json
                    )
                    """
                ),
                {
                    "trade_id": trade.trade_id,
                    "etf": trade.etf,
                    "failed_check": failed_check,
                    "reason": reason,
                    "ts": trade.ts.isoformat(),
                    "correlation_id": trade.correlation_id,
                    "payload_json": payload_json,
                },
            )

    def insert_hedge(self, hedge: HedgeInstruction) -> None:
        """Persist an emitted hedge instruction."""
        with self._engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO hedge_instructions (
                        hedge_id, parent_trade_id, etf, hedge_type, residual_delta,
                        ts, correlation_id, payload_json
                    )
                    VALUES (
                        :hedge_id, :parent_trade_id, :etf, :hedge_type, :residual_delta,
                        :ts, :correlation_id, :payload_json
                    )
                    """
                ),
                {
                    "hedge_id": hedge.hedge_id,
                    "parent_trade_id": hedge.parent_trade_id,
                    "etf": hedge.etf,
                    "hedge_type": hedge.hedge_type.value,
                    "residual_delta": hedge.residual_delta,
                    "ts": hedge.ts.isoformat(),
                    "correlation_id": hedge.correlation_id,
                    "payload_json": hedge.model_dump_json(),
                },
            )

    def table_count(self, table: str) -> int:
        """Return row count for a known booking table."""
        if table not in {"trades", "booking_exceptions", "hedge_instructions"}:
            raise ValueError(f"unsupported table: {table}")
        with self._engine.begin() as connection:
            count = connection.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
        return int(count)
