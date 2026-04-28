from datetime import datetime
import json

from app.database import getConnection, getLatestMarketFeatureDate, getLatestRecommendationDate, getPreviousMarketFeatureDate
from app.services.stock_service import getRealtimeQuotes, getStockName, isMarketOpen


def buildMarketSummaryData(userId):
    now = datetime.now()
    marketStatus = _marketStatus(now)
    latestDate, previousDate = _latestDates()
    breadth = _intradayBreadth(latestDate) if marketStatus == "盤中" else _dailyBreadth(latestDate, previousDate)
    recoRows = _latestRecommendations(limit=3)
    longRows = _latestRecommendations(strategyType="long_term", limit=3)
    strategyPerformance = _strategyPerformance()
    dataCoverage = _dataCoverage(latestDate)
    posCount, alertCount = _userCounts(userId)
    marketTrend = _trendLabel(breadth)

    return {
        "as_of": now.strftime("%Y-%m-%d %H:%M"),
        "market_status": marketStatus,
        "latest_date": latestDate or "—",
        "previous_date": previousDate or "—",
        "market_trend": marketTrend,
        "breadth": breadth,
        "recommendations": recoRows,
        "long_term": longRows,
        "strategy_performance": strategyPerformance,
        "data_coverage": dataCoverage,
        "pos_count": posCount,
        "alert_count": alertCount,
    }


def _marketStatus(now):
    if now.weekday() >= 5:
        return "休市"
    minute = now.hour * 60 + now.minute
    if minute < 9 * 60:
        return "盤前"
    if minute <= 13 * 60 + 30:
        return "盤中" if isMarketOpen(now) else "休市或即時資料不足"
    return "盤後"


def _latestDates():
    latest = getLatestMarketFeatureDate()
    previous = getPreviousMarketFeatureDate(latest)
    return latest, previous


def _intradayBreadth(latestDate):
    if not latestDate:
        return _emptyBreadth("無最新日資料")

    conn = getConnection()
    try:
        rows = conn.execute(
            """SELECT symbol, volume
               FROM stock_daily_features
               WHERE trading_date = ?
                 AND length(symbol) = 4
                 AND substr(symbol, 1, 1) != '0'
               ORDER BY volume DESC
               LIMIT 120""",
            (latestDate,),
        ).fetchall()
    finally:
        conn.close()

    symbols = [row["symbol"] for row in rows]
    quotes = getRealtimeQuotes(symbols)
    changes = [
        quote.get("change_pct")
        for quote in quotes.values()
        if quote and quote.get("change_pct") is not None
    ]
    if not changes:
        return _dailyBreadth(latestDate, None, note="即時資料不足，改用最新收盤樣本")

    return _breadthFromChanges(changes, f"即時樣本 {len(changes)} 檔")


def _dailyBreadth(latestDate, previousDate, note=None):
    if not latestDate:
        return _emptyBreadth("無最新日資料")

    conn = getConnection()
    try:
        if previousDate:
            rows = conn.execute(
                """SELECT cur.symbol, cur.close_price AS close_price, prev.close_price AS prev_close
                   FROM stock_daily_features cur
                   JOIN stock_daily_features prev
                     ON prev.symbol = cur.symbol AND prev.trading_date = ?
                   WHERE cur.trading_date = ?
                     AND length(cur.symbol) = 4
                     AND substr(cur.symbol, 1, 1) != '0'
                     AND cur.close_price IS NOT NULL
                     AND prev.close_price IS NOT NULL
                     AND prev.close_price > 0""",
                (previousDate, latestDate),
            ).fetchall()
            rawChanges = [
                (row["close_price"] - row["prev_close"]) / row["prev_close"] * 100
                for row in rows
            ]
            changes = [value for value in rawChanges if abs(value) <= 15]
            excluded = len(rawChanges) - len(changes)
            if excluded:
                suffix = f"；已排除 {excluded} 筆異常跳價樣本"
                note = (note + suffix) if note else f"收盤樣本 {len(changes)} 檔{suffix}"
        else:
            rows = conn.execute(
                """SELECT close_price FROM stock_daily_features
                   WHERE trading_date = ?
                     AND length(symbol) = 4
                     AND substr(symbol, 1, 1) != '0'
                     AND close_price IS NOT NULL""",
                (latestDate,),
            ).fetchall()
            changes = [0 for _ in rows]
    finally:
        conn.close()

    if not changes:
        return _emptyBreadth(note or "樣本不足")
    return _breadthFromChanges(changes, note or f"收盤樣本 {len(changes)} 檔")


def _breadthFromChanges(changes, note):
    up = sum(1 for value in changes if value > 0)
    down = sum(1 for value in changes if value < 0)
    flat = len(changes) - up - down
    avgChange = sum(changes) / len(changes)
    return {
        "sample_count": len(changes),
        "up_count": up,
        "down_count": down,
        "flat_count": flat,
        "avg_change_pct": round(avgChange, 2),
        "note": note,
    }


def _emptyBreadth(note):
    return {
        "sample_count": 0,
        "up_count": 0,
        "down_count": 0,
        "flat_count": 0,
        "avg_change_pct": None,
        "note": note,
    }


def _trendLabel(breadth):
    avgChange = breadth.get("avg_change_pct")
    up = breadth.get("up_count") or 0
    down = breadth.get("down_count") or 0
    if avgChange is None:
        return "資料不足"
    if avgChange > 0.4 and up > down * 1.15:
        return "偏多"
    if avgChange < -0.4 and down > up * 1.15:
        return "偏空"
    return "震盪"


def _latestRecommendations(strategyType=None, limit=3):
    strategySql = "AND strategy_type = ?" if strategyType else ""
    params = [strategyType] if strategyType else []
    recoDate = getLatestRecommendationDate()
    marketDate = getLatestMarketFeatureDate()
    if not recoDate:
        return []
    params = [marketDate, recoDate, *params]
    params.append(limit)
    conn = getConnection()
    try:
        rows = conn.execute(
            f"""SELECT r.*, f.pe, f.pb, f.dividend_yield, f.revenue_yoy,
                       f.eps, f.operating_margin, f.net_margin, f.report_period,
                       f.event_flags_json, f.event_notes_json
                FROM recommendation_snapshots r
                LEFT JOIN stock_daily_features f
                  ON f.symbol = r.symbol
                 AND f.trading_date = ?
                WHERE r.trading_date = ?
                {strategySql}
                ORDER BY r.score_total DESC
                LIMIT ?""",
            tuple(params),
        ).fetchall()
    finally:
        conn.close()

    items = []
    for row in rows:
        item = dict(row)
        item["stock_name"] = getStockName(item["symbol"])
        item["reasons"] = _loads(item.get("reasons_json"), [])
        items.append(item)
    return items


def _strategyPerformance(horizon=5):
    conn = getConnection()
    try:
        dates = [
            row["trading_date"]
            for row in conn.execute(
                """SELECT DISTINCT trading_date
                   FROM recommendation_snapshots
                   ORDER BY trading_date DESC
                   LIMIT 10"""
            ).fetchall()
        ]
        for tradingDate in dates:
            regime = _regimeForDate(conn, tradingDate)
            result = {"horizon_days": horizon, "evaluated_date": tradingDate, "regime": regime, "strategies": {}}
            hasData = False
            for strategy in ("swing", "long_term"):
                rows = conn.execute(
                    """SELECT symbol
                       FROM recommendation_snapshots
                       WHERE trading_date = ? AND strategy_type = ?""",
                    (tradingDate, strategy),
                ).fetchall()
                returns = [
                    _forwardReturn(conn, row["symbol"], tradingDate, horizon)
                    for row in rows
                ]
                returns = [value for value in returns if value is not None]
                if not returns:
                    continue
                hasData = True
                result["strategies"][strategy] = {
                    "n": len(returns),
                    "hit_rate": round(sum(1 for value in returns if value > 0) / len(returns) * 100, 1),
                    "avg_return": round(sum(returns) / len(returns), 2),
                    "best_return": round(max(returns), 2),
                    "worst_return": round(min(returns), 2),
                }
            if hasData:
                return result
    finally:
        conn.close()
    return {"horizon_days": horizon, "evaluated_date": None, "strategies": {}, "missing_data": "尚無足夠後續價格可評估"}


def _regimeForDate(conn, tradingDate):
    previous = getPreviousMarketFeatureDate(tradingDate)
    if not previous:
        return {"label": "資料不足", "avg_change_pct": None, "up_down": "—"}
    rows = conn.execute(
        """SELECT cur.close_price AS close_price, prev.close_price AS prev_close
           FROM stock_daily_features cur
           JOIN stock_daily_features prev
             ON prev.symbol = cur.symbol AND prev.trading_date = ?
           WHERE cur.trading_date = ?
             AND length(cur.symbol) = 4
             AND substr(cur.symbol, 1, 1) != '0'
             AND cur.close_price IS NOT NULL
             AND prev.close_price IS NOT NULL
             AND prev.close_price > 0""",
        (previous, tradingDate),
    ).fetchall()
    changes = [
        (row["close_price"] - row["prev_close"]) / row["prev_close"] * 100
        for row in rows
    ]
    changes = [value for value in changes if abs(value) <= 15]
    if not changes:
        return {"label": "資料不足", "avg_change_pct": None, "up_down": "—"}
    up = sum(1 for value in changes if value > 0)
    down = sum(1 for value in changes if value < 0)
    breadth = {"avg_change_pct": sum(changes) / len(changes), "up_count": up, "down_count": down}
    return {
        "label": _trendLabel(breadth),
        "avg_change_pct": round(breadth["avg_change_pct"], 2),
        "up_down": f"{up}/{down}",
    }


def _dataCoverage(latestDate):
    if not latestDate:
        return {"missing_data": "無最新市場基準日"}
    conn = getConnection()
    try:
        row = conn.execute(
            """SELECT COUNT(*) AS total,
                      SUM(CASE WHEN ma20 IS NOT NULL AND ma60 IS NOT NULL AND rsi IS NOT NULL THEN 1 ELSE 0 END) AS technical,
                      SUM(CASE WHEN pe IS NOT NULL OR pb IS NOT NULL OR eps IS NOT NULL OR roe IS NOT NULL THEN 1 ELSE 0 END) AS fundamental,
                      SUM(CASE WHEN operating_cash_flow IS NOT NULL OR free_cash_flow IS NOT NULL THEN 1 ELSE 0 END) AS cashflow,
                      SUM(CASE WHEN event_flags_json IS NOT NULL AND event_flags_json != '[]' THEN 1 ELSE 0 END) AS events
               FROM stock_daily_features
               WHERE trading_date = ?""",
            (latestDate,),
        ).fetchone()
    finally:
        conn.close()
    total = row["total"] if row else 0
    return {
        "date": latestDate,
        "total": total,
        "technical_pct": _pct(row["technical"], total) if row else None,
        "fundamental_pct": _pct(row["fundamental"], total) if row else None,
        "cashflow_pct": _pct(row["cashflow"], total) if row else None,
        "event_count": row["events"] if row else 0,
    }


def _pct(value, total):
    if not total:
        return None
    return round((value or 0) / total * 100, 1)


def _forwardReturn(conn, symbol, signalDate, horizon):
    prices = conn.execute(
        """SELECT trading_date, close_price
           FROM stock_daily_features
           WHERE symbol = ? AND trading_date >= ? AND close_price IS NOT NULL
           ORDER BY trading_date ASC
           LIMIT ?""",
        (symbol, signalDate, horizon + 1),
    ).fetchall()
    if len(prices) <= horizon:
        return None
    start = prices[0]["close_price"]
    end = prices[horizon]["close_price"]
    if not start:
        return None
    return (end - start) / start * 100


def _userCounts(userId):
    conn = getConnection()
    try:
        posCount = conn.execute(
            "SELECT COUNT(*) AS cnt FROM positions WHERE user_id = ? AND status = 'open'",
            (userId,),
        ).fetchone()["cnt"]
        alertCount = conn.execute(
            """SELECT COUNT(*) AS cnt FROM alerts
               WHERE user_id = ? AND enabled = 1
                 AND last_triggered_at >= date('now','localtime')""",
            (userId,),
        ).fetchone()["cnt"]
    finally:
        conn.close()
    return posCount, alertCount


def _loads(value, fallback):
    try:
        return json.loads(value or json.dumps(fallback))
    except Exception:
        return fallback
