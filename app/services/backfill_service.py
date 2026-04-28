import logging
import time

from app.config import (
    HISTORICAL_BACKFILL_BATCH_SIZE,
    HISTORICAL_BACKFILL_SLEEP_SECONDS,
    HISTORICAL_BACKFILL_TARGET_DAYS,
    HISTORICAL_BACKFILL_UNIVERSE_LIMIT,
)
from app.database import getConnection, getLatestMarketFeatureDate
from app.services.stock_service import fetchHistoricalDailyRows, saveBackfilledDailyPrices

logger = logging.getLogger(__name__)


def runHistoricalBackfillBatch(
    batchSize=None,
    targetDays=None,
    universeLimit=None,
    sleepSeconds=None,
):
    batchSize = int(batchSize or HISTORICAL_BACKFILL_BATCH_SIZE)
    targetDays = int(targetDays or HISTORICAL_BACKFILL_TARGET_DAYS)
    universeLimit = int(universeLimit or HISTORICAL_BACKFILL_UNIVERSE_LIMIT)
    sleepSeconds = float(HISTORICAL_BACKFILL_SLEEP_SECONDS if sleepSeconds is None else sleepSeconds)

    symbols = _selectBackfillSymbols(batchSize, targetDays, universeLimit)
    if not symbols:
        logger.info("歷史資料補齊：目前無需補資料")
        return {"attempted": 0, "inserted": 0, "symbols": []}

    totalInserted = 0
    attempted = 0
    for symbol in symbols:
        attempted += 1
        _markAttempt(symbol)
        try:
            records = fetchHistoricalDailyRows(symbol, targetDays=targetDays)
            inserted = saveBackfilledDailyPrices(symbol, records)
            historyDays = _historyDays(symbol)
            totalInserted += inserted
            _markSuccess(symbol, historyDays, targetDays)
            logger.info(
                "歷史資料補齊完成：symbol=%s inserted=%d history_days=%d",
                symbol,
                inserted,
                historyDays,
            )
        except Exception as exc:
            logger.exception("歷史資料補齊失敗：symbol=%s", symbol)
            _markFailure(symbol, exc)
        if sleepSeconds and attempted < len(symbols):
            time.sleep(sleepSeconds)

    return {"attempted": attempted, "inserted": totalInserted, "symbols": symbols}


def _selectBackfillSymbols(batchSize, targetDays, universeLimit):
    latestDate = getLatestMarketFeatureDate()
    if not latestDate:
        return []
    conn = getConnection()
    try:
        rows = conn.execute(
            """WITH universe AS (
                   SELECT f.symbol, f.volume
                   FROM stock_daily_features f
                   WHERE f.trading_date = ?
                     AND length(f.symbol) = 4
                     AND substr(f.symbol, 1, 1) != '0'
                   ORDER BY f.volume DESC
                   LIMIT ?
               ),
               coverage AS (
                   SELECT symbol, COUNT(DISTINCT trading_date) AS history_days
                   FROM stock_daily_features
                   GROUP BY symbol
               )
               SELECT u.symbol, COALESCE(c.history_days, 0) AS history_days,
                      COALESCE(s.status, 'pending') AS status,
                      s.last_attempt_at
               FROM universe u
               LEFT JOIN coverage c ON c.symbol = u.symbol
               LEFT JOIN backfill_state s ON s.symbol = u.symbol
               WHERE COALESCE(c.history_days, 0) < ?
               ORDER BY
                   CASE COALESCE(s.status, 'pending')
                       WHEN 'failed' THEN 1
                       WHEN 'pending' THEN 2
                       ELSE 3
                   END,
                   COALESCE(s.last_attempt_at, ''),
                   u.volume DESC
               LIMIT ?""",
            (latestDate, universeLimit, targetDays, batchSize),
        ).fetchall()
    finally:
        conn.close()
    return [row["symbol"] for row in rows]


def _historyDays(symbol):
    conn = getConnection()
    try:
        return conn.execute(
            "SELECT COUNT(DISTINCT trading_date) FROM stock_daily_features WHERE symbol = ?",
            (symbol,),
        ).fetchone()[0]
    finally:
        conn.close()


def _markAttempt(symbol):
    conn = getConnection()
    try:
        conn.execute(
            """INSERT INTO backfill_state (symbol, status, last_attempt_at, updated_at)
               VALUES (?, 'running', datetime('now','localtime'), datetime('now','localtime'))
               ON CONFLICT(symbol) DO UPDATE SET
                   status = 'running',
                   last_attempt_at = datetime('now','localtime'),
                   updated_at = datetime('now','localtime')""",
            (symbol,),
        )
        conn.commit()
    finally:
        conn.close()


def _markSuccess(symbol, historyDays, targetDays):
    status = "done" if historyDays >= targetDays else "partial"
    conn = getConnection()
    try:
        conn.execute(
            """UPDATE backfill_state
               SET status = ?,
                   history_days = ?,
                   last_success_at = datetime('now','localtime'),
                   error_message = '',
                   updated_at = datetime('now','localtime')
               WHERE symbol = ?""",
            (status, historyDays, symbol),
        )
        conn.commit()
    finally:
        conn.close()


def _markFailure(symbol, exc):
    conn = getConnection()
    try:
        conn.execute(
            """UPDATE backfill_state
               SET status = 'failed',
                   error_message = ?,
                   updated_at = datetime('now','localtime')
               WHERE symbol = ?""",
            (f"{exc.__class__.__name__}: {str(exc)[:180]}", symbol),
        )
        conn.commit()
    finally:
        conn.close()
