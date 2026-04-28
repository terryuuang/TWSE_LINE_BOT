from app.services.line_service import replyText, replyFlex, makePostbackQuickReply
from app.templates.flex_alert import buildAlertCard
from app.database import getConnection


# 告警功能主 handler
def handleAlert(replyToken, user, route):
    extra = route.get("extra", {})

    if extra.get("action") == "dismiss":
        _dismissAlert(replyToken, user, extra)
    elif extra.get("action") == "snooze":
        _snoozeAlert(replyToken, user, extra)
    else:
        _replyAlertList(replyToken, user)


# 回覆使用者的賣出警示清單
def _replyAlertList(replyToken, user):
    conn = getConnection()
    try:
        rows = conn.execute(
            """SELECT a.*, p.stock_name, p.avg_cost, p.quantity, p.strategy_type,
                      f.close_price
               FROM alerts a
               JOIN positions p ON p.user_id = a.user_id AND p.symbol = a.symbol AND p.status = 'open'
               LEFT JOIN stock_daily_features f
                 ON f.symbol = a.symbol
                 AND f.trading_date = (SELECT MAX(trading_date) FROM stock_daily_features WHERE symbol = a.symbol)
               WHERE a.user_id = ? AND a.enabled = 1
               ORDER BY a.updated_at DESC LIMIT 5""",
            (user["id"],),
        ).fetchall()
    finally:
        conn.close()

    quickReplies = [
        makePostbackQuickReply("手動追蹤", "task=portfolio_view", "手動追蹤"),
        makePostbackQuickReply("今日推薦", "task=reco_today", "今日推薦"),
    ]

    if not rows:
        from app.templates.flex_alert import buildNoAlertBubble
        flexDict = buildNoAlertBubble()
        replyFlex(replyToken, "追蹤狀態良好", flexDict, quickReplies)
        return

    alerts = [dict(r) for r in rows]
    flexDict = buildAlertCard(alerts)
    quickReplies.insert(0, makePostbackQuickReply("問 AI", f"task=ai_chat&symbol={alerts[0]['symbol']}", "問 AI"))
    replyFlex(replyToken, f"追蹤警示：{len(alerts)} 檔需注意", flexDict, quickReplies)


# 關閉特定告警
def _dismissAlert(replyToken, user, extra):
    alertId = extra.get("alert_id")
    if not alertId:
        replyText(replyToken, "無法辨識告警項目。")
        return
    conn = getConnection()
    try:
        conn.execute(
            "UPDATE alerts SET enabled = 0, updated_at = datetime('now','localtime') WHERE id = ? AND user_id = ?",
            (alertId, user["id"]),
        )
        conn.commit()
    finally:
        conn.close()
    quickReplies = [makePostbackQuickReply("查看追蹤", "task=portfolio_view", "手動追蹤")]
    replyText(replyToken, "已關閉此告警提醒。", quickReplies)


# 延後提醒
def _snoozeAlert(replyToken, user, extra):
    alertId = extra.get("alert_id")
    if not alertId:
        replyText(replyToken, "無法辨識告警項目。")
        return
    conn = getConnection()
    try:
        conn.execute(
            """UPDATE alerts SET cooldown_until = datetime('now','localtime','+1 day'),
                   updated_at = datetime('now','localtime')
               WHERE id = ? AND user_id = ?""",
            (alertId, user["id"]),
        )
        conn.commit()
    finally:
        conn.close()
    quickReplies = [makePostbackQuickReply("查看追蹤", "task=portfolio_view", "手動追蹤")]
    replyText(replyToken, "已延後 1 天提醒。", quickReplies)
