import logging

from app.services.alert_service import scanAllAlerts
from app.services.push_service import runDailyPush

logger = logging.getLogger(__name__)


# 每日盤後告警掃描 + 推播
def runDailyAlertCheck():
    logger.info("===== 開始盤後告警掃描 =====")

    alerts = scanAllAlerts()
    logger.info("告警掃描結果：%d 筆", len(alerts))

    runDailyPush()

    logger.info("===== 盤後告警掃描與推播完成 =====")
