import logging

from app.services.scoring_service import runDailyScoring as _runScoring
from app.database import getLatestMarketFeatureDate

logger = logging.getLogger(__name__)


# 每日評分排程任務（自動以 DB 最新交易日為基準）
def runDailyScoring():
    logger.info("===== 開始每日評分 =====")

    latestDate = getLatestMarketFeatureDate()
    if not latestDate:
        logger.warning("DB 中無交易日資料，跳過評分")
        return

    _runScoring(latestDate)
    logger.info("===== 每日評分完成（基準日：%s）=====", latestDate)
