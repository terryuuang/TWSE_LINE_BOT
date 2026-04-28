from app.services.line_service import replyText, replyFlex, makePostbackQuickReply
from app.services.stock_service import getStockGroup, getStockName, isMarketOpen
from app.services.scoring_service import computeIntradayRecommendations
from app.templates.flex_reco import buildRecoCarousel
from app.templates.flex_summary import buildDailySummary
from app.database import getConnection, getLatestFeatureDateStats, getLatestMarketFeatureDate, getLatestRecommendationDate
from app.services.chat_service import rememberRecommendationList
from app.services.market_summary_service import buildMarketSummaryData

# 通用 Quick Reply 選單
_QUICK_REPLIES_RECO = [
    makePostbackQuickReply("波段推薦", "task=reco_swing", "波段推薦"),
    makePostbackQuickReply("長投推薦", "task=reco_long", "長投推薦"),
    makePostbackQuickReply("我的最愛", "task=watchlist_view", "我的最愛"),
    makePostbackQuickReply("問 AI", "task=ai_chat", "問 AI"),
]


# 推薦功能主 handler
def handleReco(replyToken, user, route):
    task = route.get("task")

    if task == "reco_swing":
        _replyRecoList(replyToken, user, "swing")
    elif task == "reco_long":
        _replyRecoList(replyToken, user, "long_term")
    elif task == "reco_today":
        _replyTodayReco(replyToken, user)
    elif task == "daily_summary":
        _replyDailySummary(replyToken, user)
    else:
        replyText(replyToken, "請選擇推薦類型", _QUICK_REPLIES_RECO)


# 回覆指定策略的推薦清單
def _replyRecoList(replyToken, user, strategyType):
    if strategyType == "swing" and isMarketOpen():
        rows = computeIntradayRecommendations("swing", limit=5)
        if rows:
            items = _decorateRows(rows)
            rememberRecommendationList(user["id"], strategyType, items)
            flexDict = buildRecoCarousel(items, strategyType, _baselineInfo())
            quickReplies = [
                makePostbackQuickReply("換看長期", "task=reco_long", "長期推薦"),
                makePostbackQuickReply("我的最愛", "task=watchlist_view", "我的最愛"),
                makePostbackQuickReply("問 AI", "task=ai_chat", "問 AI"),
            ]
            replyFlex(replyToken, "盤中波段推薦", flexDict, quickReplies)
            return

    recoDate = getLatestRecommendationDate()
    conn = getConnection()
    try:
        rows = conn.execute(
            """SELECT * FROM recommendation_snapshots
               WHERE trading_date = ?
                 AND strategy_type = ?
               ORDER BY score_total DESC LIMIT 5""",
            (recoDate, strategyType),
        ).fetchall()
    finally:
        conn.close()

    label = "波段" if strategyType == "swing" else "長投"

    if not rows:
        quickReplies = [
            makePostbackQuickReply("換看長投", "task=reco_long", "長投推薦") if strategyType == "swing"
            else makePostbackQuickReply("換看波段", "task=reco_swing", "波段推薦"),
            makePostbackQuickReply("每日摘要", "task=daily_summary", "每日摘要"),
        ]
        replyText(replyToken, f"目前尚無{label}推薦名單，請稍後再試。", quickReplies)
        return

    items = _decorateRows(rows)
    flexDict = buildRecoCarousel(items, strategyType, _baselineInfo())
    rememberRecommendationList(user["id"], strategyType, items)
    quickReplies = [
        makePostbackQuickReply("換看長投", "task=reco_long", "長投推薦") if strategyType == "swing"
        else makePostbackQuickReply("換看波段", "task=reco_swing", "波段推薦"),
        makePostbackQuickReply("我的最愛", "task=watchlist_view", "我的最愛"),
        makePostbackQuickReply("問 AI", "task=ai_chat", "問 AI"),
    ]
    replyFlex(replyToken, f"今日{label}推薦", flexDict, quickReplies)


# 回覆今日推薦（預設波段；長投保留為獨立入口）
def _replyTodayReco(replyToken, user):
    if isMarketOpen():
        intradayRows = computeIntradayRecommendations("swing", limit=5)
        if intradayRows:
            items = _decorateRows(intradayRows)
            rememberRecommendationList(user["id"], "swing", items)
            flexDict = buildRecoCarousel(items, "swing", _baselineInfo())
            quickReplies = [
                makePostbackQuickReply("長投推薦", "task=reco_long", "長投推薦"),
                makePostbackQuickReply("我的最愛", "task=watchlist_view", "我的最愛"),
                makePostbackQuickReply("問 AI", "task=ai_chat", "問 AI"),
            ]
            replyFlex(replyToken, "盤中波段推薦", flexDict, quickReplies)
            return

    recoDate = getLatestRecommendationDate()
    conn = getConnection()
    try:
        rows = conn.execute(
            """SELECT * FROM recommendation_snapshots
               WHERE trading_date = ?
                 AND strategy_type = 'swing'
               ORDER BY score_total DESC LIMIT 5""",
            (recoDate,),
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        replyText(replyToken, "目前尚無推薦名單，請稍後再試。", _QUICK_REPLIES_RECO)
        return

    items = _decorateRows(rows)
    flexDict = buildRecoCarousel(items, "swing", _baselineInfo())
    rememberRecommendationList(user["id"], "swing", items)
    quickReplies = [
        makePostbackQuickReply("長投推薦", "task=reco_long", "長投推薦"),
        makePostbackQuickReply("我的最愛", "task=watchlist_view", "我的最愛"),
        makePostbackQuickReply("問 AI", "task=ai_chat", "問 AI"),
    ]
    replyFlex(replyToken, "今日波段推薦", flexDict, quickReplies)


# 回覆每日摘要
def _replyDailySummary(replyToken, user):
    summaryData = buildMarketSummaryData(user["id"])
    flexDict = buildDailySummary(summaryData=summaryData)
    quickReplies = [
        makePostbackQuickReply("今日推薦", "task=reco_today", "今日推薦"),
        makePostbackQuickReply("長期推薦", "task=reco_long", "長期推薦"),
        makePostbackQuickReply("問 AI", "task=ai_chat", "問 AI"),
    ]
    replyFlex(replyToken, "每日市場摘要", flexDict, quickReplies)


def _decorateRows(rows):
    rawItems = [dict(row) for row in rows]
    symbols = [item["symbol"] for item in rawItems if item.get("symbol")]
    featureMap = {}
    latestPriceMap = {}
    marketDate = getLatestMarketFeatureDate()
    if symbols and marketDate:
        placeholders = ",".join("?" for _ in symbols)
        conn = getConnection()
        try:
            featureRows = conn.execute(
                f"""SELECT symbol, trading_date AS price_source_date,
                           close_price, volume, ma5, ma20, ma60, rsi, macd,
                           pe, pb, dividend_yield, revenue_yoy,
                           eps, gross_margin, operating_margin, net_margin,
                           book_value_per_share, debt_ratio, current_ratio, roe, roa,
                           operating_cash_flow, investing_cash_flow, financing_cash_flow, free_cash_flow, cash_flow_date,
                           report_period,
                           event_flags_json, event_notes_json
                    FROM stock_daily_features
                    WHERE symbol IN ({placeholders})
                      AND trading_date = ?""",
                tuple(symbols + [marketDate]),
            ).fetchall()
        finally:
            conn.close()
        featureMap = {row["symbol"]: dict(row) for row in featureRows}

        conn = getConnection()
        try:
            latestRows = conn.execute(
                f"""SELECT f.symbol, f.trading_date AS price_source_date,
                           f.close_price, f.volume, f.ma5, f.ma20, f.ma60, f.rsi, f.macd
                    FROM stock_daily_features f
                    JOIN (
                        SELECT symbol, MAX(trading_date) AS trading_date
                        FROM stock_daily_features
                        WHERE symbol IN ({placeholders})
                        GROUP BY symbol
                    ) latest
                      ON latest.symbol = f.symbol
                     AND latest.trading_date = f.trading_date""",
                tuple(symbols),
            ).fetchall()
        finally:
            conn.close()
        latestPriceMap = {row["symbol"]: dict(row) for row in latestRows}

    items = []
    for item in rawItems:
        item["stock_name"] = getStockName(item["symbol"])
        item["industry"] = item.get("industry") or getStockGroup(item["symbol"]) or "未分類"
        item.update({k: v for k, v in featureMap.get(item["symbol"], {}).items() if k != "symbol"})
        item.update({k: v for k, v in latestPriceMap.get(item["symbol"], {}).items() if k != "symbol"})
        items.append(item)
    return items


def _baselineInfo():
    latestStats = getLatestFeatureDateStats() or {}
    marketDate = getLatestMarketFeatureDate()
    return {
        "market_feature_date": marketDate,
        "recommendation_date": getLatestRecommendationDate(marketDate),
        "latest_feature_date": latestStats.get("trading_date"),
        "latest_feature_symbol_count": latestStats.get("symbol_count"),
    }
