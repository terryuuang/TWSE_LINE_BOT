from app.services.line_service import replyText, replyFlex, makePostbackQuickReply
from app.database import getConnection, getLatestRecommendationDate
from app.services.stock_service import (
    enrichCashFlowForSymbol,
    getRealtimeQuote,
    getStockName,
    getStockType,
    getRecentTechnicalSnapshot,
    getRecentMaterialEvents,
    isMarketOpen,
    resolveStockSymbol,
    searchStocks,
)
from app.services.chat_service import rememberStockFocus
from app.templates.flex_stock import buildStockOverview


def _cashflowSummary(feature):
    operating = feature.get("operating_cash_flow")
    free = feature.get("free_cash_flow")
    if operating is None and free is None:
        return "現金流資料不足"
    if operating is not None and operating > 0 and free is not None and free > 0:
        return "營業現金流與自由現金流皆為正"
    if operating is not None and operating <= 0:
        return "營業現金流偏弱"
    if free is not None and free <= 0:
        return "自由現金流偏弱"
    return "現金流方向分歧"


def _fundamentalFlags(feature):
    flags = []
    if feature.get("roe") is not None and feature.get("roe") < 8:
        flags.append("ROE 偏弱")
    if feature.get("debt_ratio") is not None and feature.get("debt_ratio") > 70:
        flags.append("負債比偏高")
    if feature.get("current_ratio") is not None and feature.get("current_ratio") < 120:
        flags.append("流動比偏低")
    if feature.get("net_margin") is not None and feature.get("net_margin") < 0:
        flags.append("淨利率為負")
    if feature.get("revenue_yoy") is not None and feature.get("revenue_yoy") < -10:
        flags.append("營收年增轉負")
    if feature.get("operating_cash_flow") is not None and feature.get("operating_cash_flow") <= 0:
        flags.append("營業現金流偏弱")
    return flags[:4]

# 個股查詢主 handler
def handleQuery(replyToken, user, route):
    symbol = route.get("symbol")
    groups = route.get("groups")
    if not symbol and groups:
        symbol = groups[0]

    if not symbol:
        replyText(replyToken, "請輸入股票代碼或名稱，例如：查 2330、查 台積電", [
            makePostbackQuickReply("今日推薦", "task=reco_today", "今日推薦"),
        ])
        return

    view = route.get("extra", {}).get("view", "overview")

    resolvedSymbol = resolveStockSymbol(symbol)
    if not resolvedSymbol:
        candidates = searchStocks(symbol, limit=5)
        if candidates:
            candidateText = "\n".join(
                f"{item['symbol']} {item['name']}" for item in candidates
            )
            replyText(replyToken, f"找不到「{symbol}」的精確代碼，你可以試試：\n{candidateText}")
        else:
            replyText(replyToken, f"查無 {symbol} 的資料，可能尚未收錄。")
        return

    symbol = resolvedSymbol
    name = getStockName(symbol)
    cashflowResult = enrichCashFlowForSymbol(symbol)

    conn = getConnection()
    try:
        feature = conn.execute(
            """SELECT * FROM stock_daily_features
               WHERE symbol = ?
               ORDER BY trading_date DESC LIMIT 1""",
            (symbol,),
        ).fetchone()

        recoDate = getLatestRecommendationDate()
        reco = None
        if recoDate:
            reco = conn.execute(
                """SELECT * FROM recommendation_snapshots
                   WHERE symbol = ?
                     AND trading_date = ?
                   ORDER BY score_total DESC
                   LIMIT 1""",
                (symbol, recoDate),
            ).fetchone()
    finally:
        conn.close()

    if not feature:
        replyText(replyToken, f"查無 {symbol} 的資料，可能尚未收錄。", [
            makePostbackQuickReply("今日推薦", "task=reco_today", "今日推薦"),
        ])
        return

    f = dict(feature)
    technical = getRecentTechnicalSnapshot(symbol)
    for key in ("ma5", "ma20", "ma60", "rsi", "macd"):
        if technical.get(key) is not None:
            f[key] = technical[key]
    f["technical_days"] = technical.get("technical_days")
    f["stock_type"] = getStockType(symbol)
    f["fundamental_flags"] = _fundamentalFlags(f)
    f["cashflow_summary"] = _cashflowSummary(f)
    if cashflowResult and cashflowResult.get("missing_data"):
        f["cashflow_notice"] = cashflowResult["missing_data"][0]
        if cashflowResult.get("rate_limited"):
            f["cashflow_rate_limited"] = True
    materialEvents = getRecentMaterialEvents(symbol)
    if materialEvents:
        f["material_events"] = materialEvents.get("items", [])
        f["material_events_source"] = materialEvents.get("source")
        f["material_events_fetched_at"] = materialEvents.get("fetched_at")
        if materialEvents.get("missing_data") and not materialEvents.get("items"):
            f["material_events_notice"] = materialEvents["missing_data"][0]
    realtime = getRealtimeQuote(symbol) if isMarketOpen() else None

    quickReplies = [
        makePostbackQuickReply("技術面", f"task=query_stock&symbol={symbol}&view=technical", "技術面"),
        makePostbackQuickReply("基本面", f"task=query_stock&symbol={symbol}&view=fundamental", "基本面"),
        makePostbackQuickReply("AI 分析", f"task=ai_chat&symbol={symbol}", "問 AI"),
        makePostbackQuickReply("加入最愛", f"task=watchlist_add&symbol={symbol}", "加入最愛"),
    ]
    rememberStockFocus(user["id"], symbol, "query_stock")
    flexDict = buildStockOverview(symbol, name, f, realtime=realtime, reco=dict(reco) if reco else None, view=view)
    replyFlex(replyToken, f"{symbol} {name} 個股資訊", flexDict, quickReplies)
