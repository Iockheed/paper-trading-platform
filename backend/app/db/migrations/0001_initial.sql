-- Paper Trading Lab - initial schema
-- All monetary values are virtual. Simulation timestamps (ts columns) are UNIX seconds UTC.

CREATE TABLE app_settings (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE instruments (
    symbol             TEXT PRIMARY KEY,
    name               TEXT NOT NULL,
    asset_class        TEXT NOT NULL,
    timeframe          TEXT NOT NULL,
    timeframe_seconds  INTEGER NOT NULL CHECK (timeframe_seconds > 0),
    source             TEXT NOT NULL CHECK (source IN ('sample', 'user')),
    file_name          TEXT NOT NULL,
    qty_step           REAL NOT NULL DEFAULT 1 CHECK (qty_step > 0),
    enabled            INTEGER NOT NULL DEFAULT 1,
    description        TEXT NOT NULL DEFAULT '',
    created_at         TEXT NOT NULL
);

CREATE TABLE strategy_configs (
    key              TEXT PRIMARY KEY,
    enabled          INTEGER NOT NULL DEFAULT 0,
    params           TEXT NOT NULL,
    symbols          TEXT NOT NULL,
    allocation_pct   REAL NOT NULL,
    stop_loss_pct    REAL,
    take_profit_pct  REAL,
    updated_at       TEXT NOT NULL
);

CREATE TABLE account (
    id                INTEGER PRIMARY KEY CHECK (id = 1),
    initial_balance   REAL NOT NULL,
    cash              REAL NOT NULL,
    realized_pnl      REAL NOT NULL DEFAULT 0,
    total_commission  REAL NOT NULL DEFAULT 0,
    peak_equity       REAL NOT NULL,
    updated_at        TEXT NOT NULL
);

CREATE TABLE sim_state (
    id                 INTEGER PRIMARY KEY CHECK (id = 1),
    status             TEXT NOT NULL,
    cursor_ts          INTEGER,
    start_ts           INTEGER,
    day_key            TEXT,
    day_start_equity   REAL,
    day_order_count    INTEGER NOT NULL DEFAULT 0,
    daily_halt         INTEGER NOT NULL DEFAULT 0,
    halted             INTEGER NOT NULL DEFAULT 0,
    halt_reason        TEXT,
    risk_peak_equity   REAL,
    steps_processed    INTEGER NOT NULL DEFAULT 0,
    updated_at         TEXT NOT NULL
);

CREATE TABLE positions (
    symbol            TEXT NOT NULL,
    strategy          TEXT NOT NULL,
    quantity          REAL NOT NULL CHECK (quantity > 0),
    avg_price         REAL NOT NULL,
    opened_ts         INTEGER NOT NULL,
    last_price        REAL NOT NULL,
    stop_loss         REAL,
    take_profit       REAL,
    trade_realized    REAL NOT NULL DEFAULT 0,
    trade_commission  REAL NOT NULL DEFAULT 0,
    entry_qty         REAL NOT NULL DEFAULT 0,
    entry_value       REAL NOT NULL DEFAULT 0,
    exit_qty          REAL NOT NULL DEFAULT 0,
    exit_value        REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (symbol, strategy)
);

CREATE TABLE orders (
    id                TEXT PRIMARY KEY,
    client_order_id   TEXT NOT NULL UNIQUE,
    symbol            TEXT NOT NULL,
    strategy          TEXT NOT NULL,
    source            TEXT NOT NULL CHECK (source IN ('strategy', 'manual', 'risk')),
    side              TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    order_type        TEXT NOT NULL CHECK (order_type IN ('market', 'limit', 'stop')),
    quantity          REAL NOT NULL,
    created_ts        INTEGER NOT NULL,
    created_at        TEXT NOT NULL,
    limit_price       REAL,
    stop_price        REAL,
    stop_loss_pct     REAL,
    take_profit_pct   REAL,
    status            TEXT NOT NULL CHECK (status IN ('pending', 'filled', 'cancelled', 'rejected')),
    filled_ts         INTEGER,
    fill_price        REAL,
    filled_quantity   REAL,
    commission        REAL NOT NULL DEFAULT 0,
    reason            TEXT NOT NULL DEFAULT '',
    reject_reason     TEXT,
    reject_rule       TEXT,
    signal_id         TEXT,
    updated_at        TEXT NOT NULL
);
CREATE INDEX idx_orders_status ON orders (status);
CREATE INDEX idx_orders_symbol ON orders (symbol, created_ts);

CREATE TABLE transactions (
    id              TEXT PRIMARY KEY,
    order_id        TEXT NOT NULL UNIQUE REFERENCES orders (id),
    symbol          TEXT NOT NULL,
    strategy        TEXT NOT NULL,
    side            TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    quantity        REAL NOT NULL CHECK (quantity > 0),
    price           REAL NOT NULL CHECK (price > 0),
    notional        REAL NOT NULL,
    commission      REAL NOT NULL,
    spread_cost     REAL NOT NULL,
    slippage_cost   REAL NOT NULL,
    realized_pnl    REAL NOT NULL,
    cash_after      REAL NOT NULL,
    position_after  REAL NOT NULL,
    ts              INTEGER NOT NULL,
    created_at      TEXT NOT NULL,
    reason          TEXT NOT NULL DEFAULT ''
);
CREATE INDEX idx_transactions_ts ON transactions (ts);
CREATE INDEX idx_transactions_symbol ON transactions (symbol, ts);
CREATE INDEX idx_transactions_strategy ON transactions (strategy, ts);

CREATE TABLE trades (
    id            TEXT PRIMARY KEY,
    symbol        TEXT NOT NULL,
    strategy      TEXT NOT NULL,
    quantity      REAL NOT NULL,
    entry_price   REAL NOT NULL,
    exit_price    REAL NOT NULL,
    entry_ts      INTEGER NOT NULL,
    exit_ts       INTEGER NOT NULL,
    gross_pnl     REAL NOT NULL,
    commission    REAL NOT NULL,
    net_pnl       REAL NOT NULL,
    return_pct    REAL NOT NULL,
    exit_reason   TEXT NOT NULL
);
CREATE INDEX idx_trades_strategy ON trades (strategy, exit_ts);

CREATE TABLE signals (
    id              TEXT PRIMARY KEY,
    ts              INTEGER NOT NULL,
    symbol          TEXT NOT NULL,
    strategy        TEXT NOT NULL,
    action          TEXT NOT NULL CHECK (action IN ('buy', 'sell')),
    price           REAL NOT NULL,
    explanation     TEXT NOT NULL,
    outcome         TEXT NOT NULL CHECK (outcome IN ('order_created', 'rejected', 'ignored')),
    outcome_detail  TEXT,
    order_id        TEXT,
    created_at      TEXT NOT NULL,
    UNIQUE (strategy, symbol, ts, action)
);
CREATE INDEX idx_signals_ts ON signals (ts);

CREATE TABLE equity_snapshots (
    ts               INTEGER PRIMARY KEY,
    equity           REAL NOT NULL,
    cash             REAL NOT NULL,
    positions_value  REAL NOT NULL,
    realized_pnl     REAL NOT NULL,
    unrealized_pnl   REAL NOT NULL,
    drawdown_pct     REAL NOT NULL
);

CREATE TABLE logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL,
    level       TEXT NOT NULL,
    category    TEXT NOT NULL,
    message     TEXT NOT NULL,
    context     TEXT
);
CREATE INDEX idx_logs_level ON logs (level, id);
CREATE INDEX idx_logs_category ON logs (category, id);

CREATE TABLE backtests (
    id          TEXT PRIMARY KEY,
    created_at  TEXT NOT NULL,
    name        TEXT NOT NULL,
    config      TEXT NOT NULL,
    metrics     TEXT NOT NULL,
    result      TEXT NOT NULL
);
