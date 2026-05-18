CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

INSERT OR IGNORE INTO schema_version(version, applied_at)
VALUES (1, datetime('now'));

CREATE TABLE IF NOT EXISTS trades (
    trade_id TEXT PRIMARY KEY,
    etf TEXT NOT NULL,
    side TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    price REAL NOT NULL,
    currency TEXT NOT NULL,
    channel TEXT NOT NULL,
    venue TEXT,
    counterparty_agent_id TEXT,
    quote_id TEXT,
    rfq_id TEXT,
    fair_value_at_trade REAL NOT NULL,
    ts TEXT NOT NULL,
    correlation_id TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS booking_exceptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_id TEXT NOT NULL,
    etf TEXT NOT NULL,
    failed_check TEXT NOT NULL,
    reason TEXT NOT NULL,
    ts TEXT NOT NULL,
    correlation_id TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hedge_instructions (
    hedge_id TEXT PRIMARY KEY,
    parent_trade_id TEXT NOT NULL,
    etf TEXT NOT NULL,
    hedge_type TEXT NOT NULL,
    residual_delta REAL NOT NULL,
    ts TEXT NOT NULL,
    correlation_id TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
