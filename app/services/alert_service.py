import json
import logging

from app.database import getConnection

logger = logging.getLogger(__name__)


# 掃描所有使用者手動追蹤，產生告警
def scanAllAlerts():
    conn = getConnection()
    try:
        positions = conn.execute(
            """SELECT p.*, u.line_user_id,
                      f.close_price, f.ma5, f.ma20, f.ma60, f.rsi, f.volume
               FROM positions p
               JOIN users u ON u.id = p.user_id
               LEFT JOIN stock_daily_features f
                 ON f.symbol = p.symbol
                 AND f.trading_date = (SELECT MAX(trading_date) FROM stock_daily_features WHERE symbol = p.symbol)
               WHERE p.status = 'open'""",
        ).fetchall()
    finally:
        conn.close()

    alerts = []
    for row in positions:
        pos = dict(row)
        posAlerts = _checkPosition(pos)
        alerts.extend(posAlerts)

    if alerts:
        _saveAlerts(alerts)
    logger.info("告警掃描完成：共 %d 筆告警", len(alerts))
    return alerts


# 檢查單筆手動追蹤是否觸發告警
def _checkPosition(pos):
    results = []
    userId = pos.get("user_id")
    symbol = pos.get("symbol")
    avgCost = pos.get("avg_cost", 0)
    strategyType = pos.get("strategy_type", "swing")
    closePrice = pos.get("close_price")

    if not closePrice or not avgCost:
        return results

    pnlPct = ((closePrice - avgCost) / avgCost) * 100

    if strategyType == "swing":
        results.extend(_checkSwingAlerts(userId, symbol, pos, pnlPct))
    else:
        results.extend(_checkLongTermAlerts(userId, symbol, pos, pnlPct))

    return results


# 波段追蹤告警規則
def _checkSwingAlerts(userId, symbol, pos, pnlPct):
    alerts = []
    closePrice = pos.get("close_price")
    ma20 = pos.get("ma20")
    rsi = pos.get("rsi")

    # 跌破 20 日均線
    if ma20 and closePrice < ma20:
        alerts.append({
            "user_id": userId,
            "symbol": symbol,
            "alert_type": "break_ma",
            "threshold_json": json.dumps({
                "ma": "ma20",
                "reason": "跌破 20 日均線",
                "suggestion": "進入觀察賣點區，可考慮分批處理",
            }, ensure_ascii=False),
        })

    # 停損線（虧損超過 8%）
    if pnlPct < -8:
        alerts.append({
            "user_id": userId,
            "symbol": symbol,
            "alert_type": "stop_loss",
            "threshold_json": json.dumps({
                "pnl_pct": round(pnlPct, 1),
                "reason": f"虧損達 {pnlPct:.1f}%，觸及停損區",
                "suggestion": "建議檢查是否需要停損處理",
            }, ensure_ascii=False),
        })

    # RSI 過熱且有獲利 -> 停利警示
    if rsi and rsi > 80 and pnlPct > 10:
        alerts.append({
            "user_id": userId,
            "symbol": symbol,
            "alert_type": "divergence",
            "threshold_json": json.dumps({
                "rsi": rsi,
                "reason": f"RSI {rsi:.0f} 偏高，報酬 {pnlPct:.1f}%，接近停利區",
                "suggestion": "可考慮分批獲利了結",
            }, ensure_ascii=False),
        })

    return alerts


# 長投追蹤告警規則
def _checkLongTermAlerts(userId, symbol, pos, pnlPct):
    alerts = []
    closePrice = pos.get("close_price")
    ma60 = pos.get("ma60")

    # 跌破季線
    if ma60 and closePrice < ma60:
        alerts.append({
            "user_id": userId,
            "symbol": symbol,
            "alert_type": "trend_weak",
            "threshold_json": json.dumps({
                "reason": "跌破 60 日均線，長期趨勢轉弱",
                "suggestion": "建議重新檢查追蹤理由",
            }, ensure_ascii=False),
        })

    # 嚴重虧損
    if pnlPct < -15:
        alerts.append({
            "user_id": userId,
            "symbol": symbol,
            "alert_type": "stop_loss",
            "threshold_json": json.dumps({
                "pnl_pct": round(pnlPct, 1),
                "reason": f"虧損達 {pnlPct:.1f}%",
                "suggestion": "建議重新評估是否繼續持有",
            }, ensure_ascii=False),
        })

    return alerts


# 寫入告警到 DB（避免重複）
def _saveAlerts(alerts):
    conn = getConnection()
    try:
        for a in alerts:
            existing = conn.execute(
                """SELECT id FROM alerts
                   WHERE user_id = ? AND symbol = ? AND alert_type = ? AND enabled = 1
                     AND (cooldown_until IS NULL OR cooldown_until < datetime('now','localtime'))""",
                (a["user_id"], a["symbol"], a["alert_type"]),
            ).fetchone()
            if existing:
                conn.execute(
                    """UPDATE alerts SET threshold_json = ?, last_triggered_at = datetime('now','localtime'),
                           updated_at = datetime('now','localtime')
                       WHERE id = ?""",
                    (a["threshold_json"], existing["id"]),
                )
            else:
                conn.execute(
                    """INSERT INTO alerts (user_id, symbol, alert_type, threshold_json, last_triggered_at)
                       VALUES (?, ?, ?, ?, datetime('now','localtime'))""",
                    (a["user_id"], a["symbol"], a["alert_type"], a["threshold_json"]),
                )
        conn.commit()
    finally:
        conn.close()
