import sqlite3
import os
import logging

from app.config import (
    AI_SESSION_RETENTION_DAYS,
    CHAT_SESSION_RETENTION_DAYS,
    DATABASE_PATH,
    FEATURE_RETENTION_DAYS,
    PUSH_LOG_RETENTION_DAYS,
    RECOMMENDATION_RETENTION_DAYS,
    MARKET_BASELINE_MIN_SYMBOLS,
)

logger = logging.getLogger(__name__)

# 確保資料目錄存在
def _ensureDataDir():
    dirPath = os.path.dirname(DATABASE_PATH)
    if dirPath:
        os.makedirs(dirPath, exist_ok=True)


# 取得 SQLite 連線（啟用 WAL 模式）
def getConnection():
    _ensureDataDir()
    conn = sqlite3.connect(DATABASE_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    line_user_id    TEXT    NOT NULL UNIQUE,
    nickname        TEXT    DEFAULT '',
    risk_style      TEXT    DEFAULT 'moderate',
    invest_style    TEXT    DEFAULT 'swing',
    preferred_sectors TEXT  DEFAULT '',
    push_enabled    INTEGER DEFAULT 1,
    daily_push_enabled INTEGER DEFAULT 1,
    created_at      TEXT    DEFAULT (datetime('now','localtime')),
    updated_at      TEXT    DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS positions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id),
    symbol          TEXT    NOT NULL,
    stock_name      TEXT    DEFAULT '',
    strategy_type   TEXT    NOT NULL CHECK(strategy_type IN ('swing','long_term')),
    avg_cost        REAL    NOT NULL,
    quantity        REAL    NOT NULL,
    bought_at       TEXT    NOT NULL,
    note            TEXT    DEFAULT '',
    status          TEXT    DEFAULT 'open' CHECK(status IN ('open','closed')),
    created_at      TEXT    DEFAULT (datetime('now','localtime')),
    updated_at      TEXT    DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS transactions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id),
    symbol          TEXT    NOT NULL,
    action          TEXT    NOT NULL CHECK(action IN ('buy','sell')),
    price           REAL    NOT NULL,
    quantity        REAL    NOT NULL,
    traded_at       TEXT    NOT NULL,
    fee_tax_note    TEXT    DEFAULT '',
    created_at      TEXT    DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS alerts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id),
    symbol          TEXT    NOT NULL,
    alert_type      TEXT    NOT NULL,
    threshold_json  TEXT    DEFAULT '{}',
    enabled         INTEGER DEFAULT 1,
    last_triggered_at TEXT,
    cooldown_until  TEXT,
    created_at      TEXT    DEFAULT (datetime('now','localtime')),
    updated_at      TEXT    DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS recommendation_snapshots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    trading_date    TEXT    NOT NULL,
    strategy_type   TEXT    NOT NULL CHECK(strategy_type IN ('swing','long_term')),
    symbol          TEXT    NOT NULL,
    score_total     REAL    DEFAULT 0,
    score_technical REAL    DEFAULT 0,
    score_fundamental REAL  DEFAULT 0,
    score_risk      REAL    DEFAULT 0,
    score_momentum  REAL    DEFAULT 0,
    score_quality   REAL    DEFAULT 0,
    score_value     REAL    DEFAULT 0,
    score_growth    REAL    DEFAULT 0,
    score_low_risk  REAL    DEFAULT 0,
    score_liquidity REAL    DEFAULT 0,
    data_quality    REAL    DEFAULT 0,
    reasons_json    TEXT    DEFAULT '[]',
    risk_flags_json TEXT    DEFAULT '[]',
    created_at      TEXT    DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS backfill_state (
    symbol          TEXT PRIMARY KEY,
    status          TEXT DEFAULT 'pending',
    history_days    INTEGER DEFAULT 0,
    last_attempt_at TEXT,
    last_success_at TEXT,
    error_message   TEXT DEFAULT '',
    updated_at      TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS stock_daily_features (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    trading_date    TEXT    NOT NULL,
    symbol          TEXT    NOT NULL,
    close_price     REAL,
    volume          INTEGER,
    ma5             REAL,
    ma20            REAL,
    ma60            REAL,
    rsi             REAL,
    macd            REAL,
    pe              REAL,
    pb              REAL,
    dividend_yield  REAL,
    revenue_yoy     REAL,
    eps             REAL,
    gross_margin    REAL,
    operating_margin REAL,
    net_margin      REAL,
    assets_total    REAL,
    liabilities_total REAL,
    equity_total    REAL,
    current_assets  REAL,
    current_liabilities REAL,
    book_value_per_share REAL,
    debt_ratio      REAL,
    current_ratio   REAL,
    roe             REAL,
    roa             REAL,
    operating_cash_flow REAL,
    investing_cash_flow REAL,
    financing_cash_flow REAL,
    free_cash_flow   REAL,
    cash_flow_date   TEXT,
    report_period   TEXT,
    event_flags_json TEXT   DEFAULT '[]',
    event_notes_json TEXT   DEFAULT '[]',
    UNIQUE(trading_date, symbol)
);

CREATE TABLE IF NOT EXISTS watchlists (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id),
    symbol          TEXT    NOT NULL,
    created_at      TEXT    DEFAULT (datetime('now','localtime')),
    UNIQUE(user_id, symbol)
);

CREATE TABLE IF NOT EXISTS push_logs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id),
    push_type       TEXT    NOT NULL,
    symbols_json    TEXT    DEFAULT '[]',
    message_key     TEXT    DEFAULT '',
    sent_at         TEXT    DEFAULT (datetime('now','localtime')),
    delivery_status TEXT    DEFAULT 'sent'
);

CREATE TABLE IF NOT EXISTS ai_sessions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id),
    topic_type      TEXT    DEFAULT 'general',
    context_summary TEXT    DEFAULT '',
    last_symbol     TEXT    DEFAULT '',
    step            TEXT    DEFAULT '',
    step_data       TEXT    DEFAULT '{}',
    updated_at      TEXT    DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS chat_sessions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id) UNIQUE,
    topic_type      TEXT    DEFAULT 'general',
    focus_symbol    TEXT    DEFAULT '',
    focus_symbols_json TEXT DEFAULT '[]',
    last_intent     TEXT    DEFAULT '',
    context_summary TEXT    DEFAULT '',
    context_json    TEXT    DEFAULT '{}',
    created_at      TEXT    DEFAULT (datetime('now','localtime')),
    updated_at      TEXT    DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      INTEGER NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
    role            TEXT    NOT NULL CHECK(role IN ('user','assistant')),
    content         TEXT    NOT NULL,
    created_at      TEXT    DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_positions_user ON positions(user_id, status);
CREATE INDEX IF NOT EXISTS idx_alerts_user ON alerts(user_id, enabled);
CREATE INDEX IF NOT EXISTS idx_reco_date ON recommendation_snapshots(trading_date, strategy_type);
CREATE INDEX IF NOT EXISTS idx_features_date ON stock_daily_features(trading_date, symbol);
CREATE INDEX IF NOT EXISTS idx_features_symbol_date ON stock_daily_features(symbol, trading_date);
CREATE INDEX IF NOT EXISTS idx_push_user_date ON push_logs(user_id, sent_at);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON ai_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_watchlists_user ON watchlists(user_id, symbol);
CREATE INDEX IF NOT EXISTS idx_chat_sessions_user ON chat_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_chat_messages_session ON chat_messages(session_id, created_at);
"""


# 初始化所有資料表
def initDatabase():
    conn = getConnection()
    try:
        conn.executescript(_SCHEMA_SQL)
        _ensureColumn(conn, "positions", "stock_name", "TEXT DEFAULT ''")
        _ensureColumn(conn, "stock_daily_features", "revenue_yoy", "REAL")
        _ensureColumn(conn, "stock_daily_features", "eps", "REAL")
        _ensureColumn(conn, "stock_daily_features", "gross_margin", "REAL")
        _ensureColumn(conn, "stock_daily_features", "operating_margin", "REAL")
        _ensureColumn(conn, "stock_daily_features", "net_margin", "REAL")
        _ensureColumn(conn, "stock_daily_features", "assets_total", "REAL")
        _ensureColumn(conn, "stock_daily_features", "liabilities_total", "REAL")
        _ensureColumn(conn, "stock_daily_features", "equity_total", "REAL")
        _ensureColumn(conn, "stock_daily_features", "current_assets", "REAL")
        _ensureColumn(conn, "stock_daily_features", "current_liabilities", "REAL")
        _ensureColumn(conn, "stock_daily_features", "book_value_per_share", "REAL")
        _ensureColumn(conn, "stock_daily_features", "debt_ratio", "REAL")
        _ensureColumn(conn, "stock_daily_features", "current_ratio", "REAL")
        _ensureColumn(conn, "stock_daily_features", "roe", "REAL")
        _ensureColumn(conn, "stock_daily_features", "roa", "REAL")
        _ensureColumn(conn, "stock_daily_features", "operating_cash_flow", "REAL")
        _ensureColumn(conn, "stock_daily_features", "investing_cash_flow", "REAL")
        _ensureColumn(conn, "stock_daily_features", "financing_cash_flow", "REAL")
        _ensureColumn(conn, "stock_daily_features", "free_cash_flow", "REAL")
        _ensureColumn(conn, "stock_daily_features", "cash_flow_date", "TEXT")
        _ensureColumn(conn, "stock_daily_features", "report_period", "TEXT")
        _ensureColumn(conn, "stock_daily_features", "event_flags_json", "TEXT DEFAULT '[]'")
        _ensureColumn(conn, "stock_daily_features", "event_notes_json", "TEXT DEFAULT '[]'")
        _ensureColumn(conn, "recommendation_snapshots", "score_momentum", "REAL DEFAULT 0")
        _ensureColumn(conn, "recommendation_snapshots", "score_quality", "REAL DEFAULT 0")
        _ensureColumn(conn, "recommendation_snapshots", "score_value", "REAL DEFAULT 0")
        _ensureColumn(conn, "recommendation_snapshots", "score_growth", "REAL DEFAULT 0")
        _ensureColumn(conn, "recommendation_snapshots", "score_low_risk", "REAL DEFAULT 0")
        _ensureColumn(conn, "recommendation_snapshots", "score_liquidity", "REAL DEFAULT 0")
        _ensureColumn(conn, "recommendation_snapshots", "data_quality", "REAL DEFAULT 0")
        conn.commit()
        logger.info("資料庫初始化完成：%s", DATABASE_PATH)
    finally:
        conn.close()


def _ensureColumn(conn, tableName, columnName, columnSql):
    columns = conn.execute(f"PRAGMA table_info({tableName})").fetchall()
    if any(row["name"] == columnName for row in columns):
        return
    conn.execute(f"ALTER TABLE {tableName} ADD COLUMN {columnName} {columnSql}")


def getLatestMarketFeatureDate(minSymbols=MARKET_BASELINE_MIN_SYMBOLS):
    conn = getConnection()
    try:
        row = conn.execute(
            """SELECT trading_date
               FROM stock_daily_features
               GROUP BY trading_date
               HAVING COUNT(*) >= ?
               ORDER BY trading_date DESC
               LIMIT 1""",
            (minSymbols,),
        ).fetchone()
        return row["trading_date"] if row else None
    finally:
        conn.close()


def getPreviousMarketFeatureDate(latestDate=None, minSymbols=MARKET_BASELINE_MIN_SYMBOLS):
    latestDate = latestDate or getLatestMarketFeatureDate(minSymbols=minSymbols)
    if not latestDate:
        return None
    conn = getConnection()
    try:
        row = conn.execute(
            """SELECT trading_date
               FROM stock_daily_features
               WHERE trading_date < ?
               GROUP BY trading_date
               HAVING COUNT(*) >= ?
               ORDER BY trading_date DESC
               LIMIT 1""",
            (latestDate, minSymbols),
        ).fetchone()
        return row["trading_date"] if row else None
    finally:
        conn.close()


def getLatestRecommendationDate(marketDate=None):
    marketDate = marketDate or getLatestMarketFeatureDate()
    if not marketDate:
        return None
    conn = getConnection()
    try:
        row = conn.execute(
            """SELECT MAX(trading_date) AS trading_date
               FROM recommendation_snapshots
               WHERE trading_date <= ?""",
            (marketDate,),
        ).fetchone()
        return row["trading_date"] if row and row["trading_date"] else None
    finally:
        conn.close()


def getLatestFeatureDateStats():
    conn = getConnection()
    try:
        row = conn.execute(
            """SELECT trading_date, COUNT(*) AS symbol_count
               FROM stock_daily_features
               GROUP BY trading_date
               ORDER BY trading_date DESC
               LIMIT 1"""
        ).fetchone()
        if not row:
            return None
        return {"trading_date": row["trading_date"], "symbol_count": row["symbol_count"]}
    finally:
        conn.close()


# 取得或建立使用者
def getOrCreateUser(lineUserId, nickname=""):
    conn = getConnection()
    try:
        row = conn.execute(
            "SELECT * FROM users WHERE line_user_id = ?", (lineUserId,)
        ).fetchone()
        if row:
            return dict(row)
        conn.execute(
            "INSERT INTO users (line_user_id, nickname) VALUES (?, ?)",
            (lineUserId, nickname),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM users WHERE line_user_id = ?", (lineUserId,)
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


def cleanupOldData():
    conn = getConnection()
    try:
        deleted = {
            "stock_daily_features": conn.execute(
                "DELETE FROM stock_daily_features WHERE trading_date < date('now','localtime', ?)",
                (f"-{FEATURE_RETENTION_DAYS} days",),
            ).rowcount,
            "recommendation_snapshots": conn.execute(
                "DELETE FROM recommendation_snapshots WHERE trading_date < date('now','localtime', ?)",
                (f"-{RECOMMENDATION_RETENTION_DAYS} days",),
            ).rowcount,
            "push_logs": conn.execute(
                "DELETE FROM push_logs WHERE sent_at < datetime('now','localtime', ?)",
                (f"-{PUSH_LOG_RETENTION_DAYS} days",),
            ).rowcount,
            "ai_sessions": conn.execute(
                "DELETE FROM ai_sessions WHERE updated_at < datetime('now','localtime', ?)",
                (f"-{AI_SESSION_RETENTION_DAYS} days",),
            ).rowcount,
            "chat_messages": conn.execute(
                """DELETE FROM chat_messages
                   WHERE session_id IN (
                       SELECT id FROM chat_sessions
                       WHERE updated_at < datetime('now','localtime', ?)
                   )""",
                (f"-{CHAT_SESSION_RETENTION_DAYS} days",),
            ).rowcount,
        }
        deleted["chat_sessions"] = conn.execute(
            "DELETE FROM chat_sessions WHERE updated_at < datetime('now','localtime', ?)",
            (f"-{CHAT_SESSION_RETENTION_DAYS} days",),
        ).rowcount
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        logger.info("資料清理完成：%s", deleted)
        return deleted
    finally:
        conn.close()
