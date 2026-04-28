import logging

from app.services.stock_service import (
    findLatestTradingDate,
    fetchTWSEDailyQuotes,
    fetchTPExDailyQuotes,
    fetchTWSEPERatio,
    fetchTPEXPERatio,
    fetchRevenueYoY,
    fetchFinancialMetrics,
    fetchMarketEventFlags,
    refreshDailyQuotes,
    refreshFeatureEnhancements,
    runCashflowCoverageBatch,
    runTechnicalCoverageBatch,
    saveDailyFeatures,
    updateTechnicalIndicators,
)
from app.database import getConnection
from app.config import CASHFLOW_COVERAGE_ENABLED, MARKET_BASELINE_MIN_SYMBOLS, TECHNICAL_COVERAGE_ENABLED

logger = logging.getLogger(__name__)


# 每日盤前 ETL 任務
def runDailyETL():
    logger.info("===== 開始每日 ETL =====")

    tradingDate = findLatestTradingDate()
    if not tradingDate:
        logger.warning("近 7 天內找不到有效交易日，跳過 ETL")
        return

    tradingDateStr = tradingDate.isoformat()
    dateStrTWSE = tradingDate.strftime("%Y%m%d")

    # 檢查是否已有該交易日資料
    conn = getConnection()
    try:
        existing = conn.execute(
            "SELECT COUNT(*) as cnt FROM stock_daily_features WHERE trading_date = ?",
            (tradingDateStr,),
        ).fetchone()["cnt"]
    finally:
        conn.close()

    if existing >= MARKET_BASELINE_MIN_SYMBOLS:
        logger.info("交易日 %s 行情資料已存在（%d 筆），刷新行情、財報與事件指標", tradingDateStr, existing)
        refreshDailyQuotes(tradingDateStr)
        refreshFeatureEnhancements(tradingDateStr)
        updateTechnicalIndicators(tradingDateStr)
        _runCoverageBatches(tradingDateStr)
        return
    if existing > 0:
        logger.warning(
            "交易日 %s 只有 %d 筆，低於完整市場門檻 %d；視為 partial backfill，重新抓全市場行情",
            tradingDateStr,
            existing,
            MARKET_BASELINE_MIN_SYMBOLS,
        )

    # 抓取上市行情
    twseRecords = fetchTWSEDailyQuotes(dateStrTWSE)

    # 抓取上櫃行情（民國年格式）
    rocDate = f"{tradingDate.year - 1911}/{tradingDate.month:02d}/{tradingDate.day:02d}"
    tpexRecords = fetchTPExDailyQuotes(rocDate)

    allRecords = twseRecords + tpexRecords
    if not allRecords:
        logger.warning("交易日 %s 無法取得行情資料", tradingDateStr)
        return

    # 抓取上市/上櫃估值與月營收 YoY
    peData = fetchTWSEPERatio(dateStrTWSE)
    peData.update(fetchTPEXPERatio())
    revenueData = fetchRevenueYoY()
    financialData = fetchFinancialMetrics()
    eventData = fetchMarketEventFlags()

    # 寫入每日特徵
    saveDailyFeatures(tradingDateStr, allRecords, peData, revenueData, financialData, eventData)

    # 計算技術指標
    updateTechnicalIndicators(tradingDateStr)
    _runCoverageBatches(tradingDateStr)

    logger.info("===== 每日 ETL 完成：%s，%d 檔 =====", tradingDateStr, len(allRecords))


def _runCoverageBatches(tradingDateStr):
    if TECHNICAL_COVERAGE_ENABLED:
        runTechnicalCoverageBatch(tradingDateStr)
    if CASHFLOW_COVERAGE_ENABLED:
        runCashflowCoverageBatch(tradingDateStr)
