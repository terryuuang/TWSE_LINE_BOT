import json
import logging
from datetime import date

from app.database import getConnection, getLatestRecommendationDate
from app.services.line_service import pushFlex, makePostbackQuickReply
from app.services.market_summary_service import buildMarketSummaryData
from app.services.stock_service import getStockName
from app.templates.flex_alert import buildAlertCard
from app.templates.flex_summary import buildDailySummary
from app.templates.flex_reco import buildRecoCarousel

logger = logging.getLogger(__name__)


# 每日推播主流程
def runDailyPush():
    from app.config import ENABLE_PUSH
    if not ENABLE_PUSH:
        logger.info("管理員已關閉主動推播（ENABLE_PUSH=false），跳過")
        return

    conn = getConnection()
    try:
        users = conn.execute(
            "SELECT * FROM users WHERE push_enabled = 1 AND daily_push_enabled = 1"
        ).fetchall()
    finally:
        conn.close()

    today = date.today().isoformat()
    pushed = 0

    for user in users:
        u = dict(user)
        if _hasPushedToday(u["id"], today):
            continue
        try:
            _pushForUser(u, today)
            pushed += 1
        except Exception:
            logger.exception("推播失敗：user_id=%s", u["id"])

    logger.info("每日推播完成：%d / %d 位使用者", pushed, len(users))


# 檢查今日是否已推過
def _hasPushedToday(userId, today):
    conn = getConnection()
    try:
        row = conn.execute(
            "SELECT COUNT(*) as cnt FROM push_logs WHERE user_id = ? AND sent_at >= ?",
            (userId, today),
        ).fetchone()
        return row["cnt"] > 0
    finally:
        conn.close()


# 對單一使用者推播（依優先序合併）
def _pushForUser(user, today):
    userId = user["id"]
    lineUserId = user["line_user_id"]
    conn = getConnection()

    try:
        # 優先 1：賣出警示
        alerts = conn.execute(
            """SELECT a.*, p.stock_name, p.avg_cost, p.quantity, p.strategy_type, f.close_price
               FROM alerts a
               JOIN positions p ON p.user_id = a.user_id AND p.symbol = a.symbol AND p.status = 'open'
               LEFT JOIN stock_daily_features f ON f.symbol = a.symbol
                 AND f.trading_date = (SELECT MAX(trading_date) FROM stock_daily_features WHERE symbol = a.symbol)
               WHERE a.user_id = ? AND a.enabled = 1
                 AND a.last_triggered_at >= ?
               ORDER BY a.alert_type LIMIT 3""",
            (userId, today),
        ).fetchall()

        if alerts:
            alertList = [dict(a) for a in alerts]
            flexDict = buildAlertCard(alertList)
            symbols = [a["symbol"] for a in alertList]
            pushFlex(lineUserId, f"追蹤警示：{len(alertList)} 檔需注意", flexDict)
            _logPush(userId, "alert", symbols)
            return

        # 優先 2：今日推薦
        recoDate = getLatestRecommendationDate()
        recos = []
        if recoDate:
            recos = conn.execute(
                """SELECT * FROM recommendation_snapshots
                   WHERE trading_date = ?
                     AND strategy_type = 'swing'
                   ORDER BY score_total DESC LIMIT 3""",
                (recoDate,),
            ).fetchall()

        if recos:
            recoList = []
            for r in recos:
                item = dict(r)
                item["stock_name"] = getStockName(item["symbol"])
                recoList.append(item)
            flexDict = buildRecoCarousel(recoList, "swing")
            symbols = [r["symbol"] for r in recoList]
            quickReplies = [
                makePostbackQuickReply("我的最愛", "task=watchlist_view"),
                makePostbackQuickReply("問 AI", "task=ai_chat"),
            ]
            pushFlex(lineUserId, f"今日推薦：{len(recoList)} 檔值得關注", flexDict, quickReplies)
            _logPush(userId, "reco", symbols)
            return

        # 優先 3：每日摘要
        flexDict = buildDailySummary(summaryData=buildMarketSummaryData(userId))
        pushFlex(lineUserId, "今日市場摘要", flexDict)
        _logPush(userId, "summary", [])

    finally:
        conn.close()


# 記錄推播 log
def _logPush(userId, pushType, symbols):
    conn = getConnection()
    try:
        conn.execute(
            """INSERT INTO push_logs (user_id, push_type, symbols_json)
               VALUES (?, ?, ?)""",
            (userId, pushType, json.dumps(symbols)),
        )
        conn.commit()
    finally:
        conn.close()
