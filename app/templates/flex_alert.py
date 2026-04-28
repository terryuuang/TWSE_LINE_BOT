import json

_PRIMARY = "#2B5CE6"
_RED = "#DC2626"
_AMBER = "#D97706"
_GREEN = "#16A34A"
_GRAY = "#6B7280"
_DARK = "#111827"


# 建立告警卡片（多筆告警用 carousel）
def buildAlertCard(alerts):
    if len(alerts) == 1:
        return _buildAlertBubble(alerts[0])
    bubbles = [_buildAlertBubble(a) for a in alerts[:5]]
    return {"type": "carousel", "contents": bubbles}


# 單張告警 bubble
def _buildAlertBubble(alert):
    symbol = alert.get("symbol", "----")
    stockName = alert.get("stock_name", symbol)
    alertType = alert.get("alert_type", "unknown")
    avgCost = alert.get("avg_cost", 0)
    closePrice = alert.get("close_price")
    alertId = alert.get("id", "")

    returnPct = "—"
    returnColor = _GRAY
    if closePrice and avgCost and avgCost > 0:
        pct = ((closePrice - avgCost) / avgCost) * 100
        returnPct = f"{pct:+.1f}%"
        returnColor = _GREEN if pct >= 0 else _RED

    thresholds = json.loads(alert.get("threshold_json", "{}"))
    reason = thresholds.get("reason", _getAlertReason(alertType))
    suggestion = thresholds.get("suggestion", "建議評估是否分批處理")

    isCritical = alertType in ("break_ma", "stop_loss")
    headerBg = _RED if isCritical else _AMBER
    levelText = "高風險" if isCritical else "注意"

    return {
        "type": "bubble",
        "size": "kilo",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": headerBg,
            "paddingAll": "14px",
            "spacing": "xs",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": f"{symbol} {stockName}", "color": "#FFFFFF", "weight": "bold", "size": "md", "flex": 3},
                        {"type": "text", "text": levelText, "color": "#FFFFFF", "size": "xs", "align": "end", "gravity": "center", "flex": 1},
                    ],
                },
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "md",
            "paddingAll": "16px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "報酬率", "size": "xs", "color": _GRAY},
                        {"type": "text", "text": returnPct, "size": "lg", "weight": "bold", "color": returnColor, "align": "end"},
                    ],
                    "alignItems": "center",
                },
                {"type": "separator", "color": "#E5E7EB"},
                {"type": "text", "text": reason, "size": "sm", "wrap": True, "color": _DARK},
                {"type": "text", "text": suggestion, "size": "xs", "wrap": True, "color": "#9CA3AF"},
            ],
        },
        "footer": {
            "type": "box",
            "layout": "horizontal",
            "spacing": "md",
            "paddingAll": "12px",
            "contents": [
                {
                    "type": "button",
                    "action": {"type": "postback", "label": "AI 建議", "data": f"task=ai_chat&symbol={symbol}"},
                    "style": "primary",
                    "height": "sm",
                    "color": _PRIMARY,
                },
                {
                    "type": "button",
                    "action": {"type": "postback", "label": "暫不處理", "data": f"task=sell_alerts&action=snooze&alert_id={alertId}"},
                    "style": "link",
                    "height": "sm",
                    "color": _GRAY,
                },
            ],
        },
    }


# 無告警時的提示 bubble
def buildNoAlertBubble():
    return {
        "type": "bubble",
        "size": "kilo",
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "md",
            "paddingAll": "24px",
            "justifyContent": "center",
            "alignItems": "center",
            "contents": [
                {"type": "text", "text": "目前沒有需要注意的追蹤標的", "size": "md", "color": _DARK, "align": "center"},
                {"type": "text", "text": "系統會在偵測到風險時主動通知您", "size": "xs", "color": _GRAY, "align": "center", "wrap": True},
            ],
        },
    }


# 依告警類型取得預設原因描述
def _getAlertReason(alertType):
    reasons = {
        "break_ma": "股價跌破關鍵均線支撐",
        "stop_loss": "已觸及預設停損位",
        "volume_spike": "出現異常放量下跌",
        "divergence": "量價結構出現背離",
        "trend_weak": "中期趨勢轉弱",
        "fundamental_weak": "近期基本面數據轉差",
        "overvalued": "估值指標偏高",
    }
    return reasons.get(alertType, "系統偵測到風險訊號")
