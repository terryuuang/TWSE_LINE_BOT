import logging
from apscheduler.schedulers.background import BackgroundScheduler

from app.config import (
    CASHFLOW_COVERAGE_ENABLED,
    CASHFLOW_COVERAGE_INTERVAL_MINUTES,
    ENABLE_SCHEDULER,
    HISTORICAL_BACKFILL_ENABLED,
    HISTORICAL_BACKFILL_INTERVAL_MINUTES,
    TECHNICAL_COVERAGE_ENABLED,
    TECHNICAL_COVERAGE_INTERVAL_MINUTES,
)

logger = logging.getLogger(__name__)

_scheduler = BackgroundScheduler(timezone="Asia/Taipei")


# 啟動所有排程任務
def startScheduler():
    if not ENABLE_SCHEDULER:
        logger.info("排程器已關閉（ENABLE_SCHEDULER=false），略過啟動")
        return

    if _scheduler.running:
        logger.info("排程器已啟動，略過重複啟動")
        return

    from app.scheduler.daily_etl import runDailyETL
    from app.scheduler.daily_scoring import runDailyScoring
    from app.scheduler.daily_alert import runDailyAlertCheck
    from app.database import cleanupOldData
    from app.services.backfill_service import runHistoricalBackfillBatch
    from app.services.stock_service import runCashflowCoverageBatch, runTechnicalCoverageBatch

    # 盤前 08:00 - 資料更新 + 評分
    _scheduler.add_job(runDailyETL, "cron", hour=8, minute=0, id="daily_etl", replace_existing=True, max_instances=1)
    _scheduler.add_job(runDailyScoring, "cron", hour=8, minute=30, id="daily_scoring", replace_existing=True, max_instances=1)

    # 盤後 14:30 - 告警檢查 + 推播
    _scheduler.add_job(runDailyAlertCheck, "cron", hour=14, minute=30, id="daily_alert", replace_existing=True, max_instances=1)
    _scheduler.add_job(cleanupOldData, "cron", hour=3, minute=45, id="daily_cleanup", replace_existing=True, max_instances=1)
    if HISTORICAL_BACKFILL_ENABLED:
        _scheduler.add_job(
            runHistoricalBackfillBatch,
            "interval",
            minutes=HISTORICAL_BACKFILL_INTERVAL_MINUTES,
            id="historical_backfill",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        _scheduler.add_job(
            runHistoricalBackfillBatch,
            "date",
            id="historical_backfill_startup",
            replace_existing=True,
            max_instances=1,
        )
    if TECHNICAL_COVERAGE_ENABLED:
        _scheduler.add_job(
            runTechnicalCoverageBatch,
            "interval",
            minutes=TECHNICAL_COVERAGE_INTERVAL_MINUTES,
            id="technical_coverage",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
    if CASHFLOW_COVERAGE_ENABLED:
        _scheduler.add_job(
            runCashflowCoverageBatch,
            "interval",
            minutes=CASHFLOW_COVERAGE_INTERVAL_MINUTES,
            id="cashflow_coverage",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

    _scheduler.start()
    logger.info(
        "排程器已啟動：資料清理(03:45)、盤前 ETL(08:00)、評分(08:30)、盤後告警(14:30)、歷史補資料=%s、技術覆蓋=%s、現金流覆蓋=%s",
        "on" if HISTORICAL_BACKFILL_ENABLED else "off",
        "on" if TECHNICAL_COVERAGE_ENABLED else "off",
        "on" if CASHFLOW_COVERAGE_ENABLED else "off",
    )
