import json
from datetime import datetime

from app.database import getConnection, getLatestMarketFeatureDate, getLatestRecommendationDate
from app.services.market_summary_service import buildMarketSummaryData
from app.services.scoring_service import scoreFeature
from app.services.stock_service import (
    enrichCashFlowForSymbol,
    findStockSymbolInText,
    getRealtimeQuote,
    getRecentTechnicalSnapshot,
    getRecentMaterialEvents,
    getStockGroup,
    getStockName,
    getStockType,
    resolveStockSymbol,
)

def detectIntent(text):
    text = text or ""
    intents = []
    keywordMap = {
        "realtime": ("即時", "現在", "現價", "盤中", "追", "上車"),
        "technical": ("技術", "MA", "均線", "RSI", "MACD", "K線", "支撐", "壓力", "停損", "停利"),
        "fundamental": ("基本面", "長投", "EPS", "本益比", "PE", "PB", "殖利率", "營收", "淨利", "財報"),
        "risk": ("風險", "注意股", "處置", "暫停", "過熱"),
        "market": ("大盤", "台股", "市場", "盤勢", "加權", "櫃買"),
        "recommendation": ("推薦", "名單", "明牌", "哪檔", "第二檔", "第一檔"),
    }
    for intent, keywords in keywordMap.items():
        if any(keyword in text for keyword in keywords):
            intents.append(intent)
    return intents or ["general"]


def extractExplicitSymbol(text):
    return findStockSymbolInText(text)


def buildGroundedContext(user, rawText, symbol=None):
    intent = detectIntent(rawText)
    symbol = resolveStockSymbol(symbol) if symbol else extractExplicitSymbol(rawText)
    context = {
        "as_of": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "intent": intent,
        "symbol": symbol,
        "missing_data": [],
        "stock": None,
        "market": None,
    }

    if symbol:
        context["stock"] = _stockContext(user, symbol)
        context["missing_data"].extend(context["stock"].get("missing_data", []))
    else:
        if "fundamental" in intent and "ETF" in rawText.upper():
            context["missing_data"].append("未指定 ETF 代碼或名稱，無法查該 ETF 資料")
        context["market"] = buildMarketSummaryData(user["id"])
        if not context["market"].get("breadth", {}).get("sample_count"):
            context["missing_data"].append("市場樣本資料不足")

    return context


def contextToPrompt(context):
    return (
        "以下資料是回答唯一依據。不要使用未提供的數字或事件；缺資料就明確說缺資料。\n"
        + json.dumps(context, ensure_ascii=False, indent=2, default=str)
    )


def _stockContext(user, symbol):
    cashflowResult = enrichCashFlowForSymbol(symbol)
    stock = {
        "symbol": symbol,
        "name": getStockName(symbol),
        "type": getStockType(symbol) or "unknown",
        "industry": getStockGroup(symbol) or "未分類",
        "as_of": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "realtime": None,
        "technical": None,
        "daily_feature": None,
        "industry_context": None,
        "material_events": None,
        "current_signal": None,
        "recommendation": None,
        "manual_tracking": None,
        "missing_data": [],
    }

    if cashflowResult and cashflowResult.get("missing_data"):
        stock["missing_data"].extend(cashflowResult["missing_data"])

    realtime = getRealtimeQuote(symbol)
    if realtime:
        stock["realtime"] = realtime
    else:
        stock["missing_data"].append("即時報價 unavailable")

    technical = getRecentTechnicalSnapshot(symbol)
    if technical:
        stock["technical"] = technical
        if technical.get("ma60") is None:
            stock["missing_data"].append("MA60 需要 60 日資料，目前近期樣本不足")
    else:
        stock["missing_data"].append("近期技術資料 unavailable")

    materialEvents = getRecentMaterialEvents(symbol)
    if materialEvents:
        stock["material_events"] = {
            "source": materialEvents.get("source"),
            "source_url": materialEvents.get("source_url"),
            "fetched_at": materialEvents.get("fetched_at"),
            "items": materialEvents.get("items", []),
            "note": "MOPS 重大訊息屬公司公告事件，不能直接視為價格預測。",
        }
        if materialEvents.get("missing_data") and not materialEvents.get("items"):
            stock["missing_data"].extend(materialEvents["missing_data"])

    conn = getConnection()
    try:
        feature = _loadMergedFeature(conn, symbol)
        if feature:
            f = dict(feature)
            stock["daily_feature"] = {
                "trading_date": f.get("trading_date"),
                "market_fundamental_date": f.get("market_fundamental_date"),
                "price_source_date": f.get("price_source_date"),
                "close_price": f.get("close_price"),
                "volume": f.get("volume"),
                "ma5": f.get("ma5"),
                "ma20": f.get("ma20"),
                "ma60": f.get("ma60"),
                "rsi": f.get("rsi"),
                "macd": f.get("macd"),
                "pe": f.get("pe"),
                "pb": f.get("pb"),
                "dividend_yield": f.get("dividend_yield"),
                "revenue_yoy": f.get("revenue_yoy"),
                "eps": f.get("eps"),
                "gross_margin": f.get("gross_margin"),
                "operating_margin": f.get("operating_margin"),
                "net_margin": f.get("net_margin"),
                "book_value_per_share": f.get("book_value_per_share"),
                "debt_ratio": f.get("debt_ratio"),
                "current_ratio": f.get("current_ratio"),
                "roe": f.get("roe"),
                "roa": f.get("roa"),
                "operating_cash_flow": f.get("operating_cash_flow"),
                "investing_cash_flow": f.get("investing_cash_flow"),
                "financing_cash_flow": f.get("financing_cash_flow"),
                "free_cash_flow": f.get("free_cash_flow"),
                "cash_flow_date": f.get("cash_flow_date"),
                "cashflow_summary": _cashflowSummary(f),
                "fundamental_flags": _fundamentalFlags(f),
                "report_period": f.get("report_period"),
                "event_flags": _loads(f.get("event_flags_json"), []),
                "event_notes": _loads(f.get("event_notes_json"), []),
            }
            stock["industry_context"] = _industryContext(conn, f)
            stock["current_signal"] = _currentSignal(f, realtime)
            if cashflowResult and cashflowResult.get("missing_data"):
                stock["daily_feature"]["cashflow_notice"] = cashflowResult["missing_data"][0]
                if cashflowResult.get("rate_limited"):
                    stock["daily_feature"]["cashflow_rate_limited"] = True
            _appendFundamentalMissing(stock, f)
        else:
            stock["missing_data"].append("DB 無最新日資料")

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
        if reco:
            r = dict(reco)
            stock["recommendation"] = {
                "trading_date": r.get("trading_date"),
                "strategy_type": r.get("strategy_type"),
                "score_total": r.get("score_total"),
                "score_momentum": r.get("score_momentum"),
                "score_quality": r.get("score_quality"),
                "score_value": r.get("score_value"),
                "score_growth": r.get("score_growth"),
                "score_low_risk": r.get("score_low_risk"),
                "score_liquidity": r.get("score_liquidity"),
                "data_quality": r.get("data_quality"),
                "is_stale": bool(
                    stock.get("daily_feature")
                    and stock["daily_feature"].get("price_source_date")
                    and r.get("trading_date") != stock["daily_feature"].get("price_source_date")
                ),
                "note": "推薦快照使用最新完整市場日；若 price_source_date 較新，請優先參考 current_signal 作為當下估算。",
                "reasons": _loads(r.get("reasons_json"), []),
                "risks": _loads(r.get("risk_flags_json"), []),
            }
        else:
            stock["missing_data"].append("無模型推薦快照")

        pos = conn.execute(
            """SELECT * FROM positions
               WHERE user_id = ? AND symbol = ? AND status = 'open'""",
            (user["id"], symbol),
        ).fetchone()
        if pos:
            p = dict(pos)
            stock["manual_tracking"] = {
                "avg_cost": p.get("avg_cost"),
                "quantity": p.get("quantity"),
                "strategy_type": p.get("strategy_type"),
                "bought_at": p.get("bought_at"),
                "note": "手動追蹤資料，未連接券商帳戶",
            }
    finally:
        conn.close()

    return stock


def _loadMergedFeature(conn, symbol):
    latestPrice = conn.execute(
        """SELECT * FROM stock_daily_features
           WHERE symbol = ? ORDER BY trading_date DESC LIMIT 1""",
        (symbol,),
    ).fetchone()
    marketDate = getLatestMarketFeatureDate()
    marketFeature = None
    if marketDate:
        marketFeature = conn.execute(
            """SELECT * FROM stock_daily_features
               WHERE symbol = ? AND trading_date = ?""",
            (symbol, marketDate),
        ).fetchone()

    if not latestPrice and not marketFeature:
        return None

    merged = dict(marketFeature or latestPrice)
    latest = dict(latestPrice or {})
    for key in ("trading_date", "close_price", "volume", "ma5", "ma20", "ma60", "rsi", "macd"):
        if latest.get(key) is not None:
            merged[key] = latest[key]
    for key in ("operating_cash_flow", "investing_cash_flow", "financing_cash_flow", "free_cash_flow", "cash_flow_date"):
        if latest.get(key) is not None:
            merged[key] = latest[key]
    merged["price_source_date"] = latest.get("trading_date")
    merged["market_fundamental_date"] = marketDate
    return merged


def _currentSignal(feature, realtime):
    f = dict(feature)
    if realtime and realtime.get("price") is not None:
        f["close_price"] = realtime["price"]
        f["volume"] = realtime.get("volume") or f.get("volume")
    swing = scoreFeature(f, "swing")
    longTerm = scoreFeature(f, "long_term")
    return {
        "as_of": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "basis": "realtime_price" if realtime and realtime.get("price") is not None else "latest_price_feature",
        "swing": _signalSummary(swing),
        "long_term": _signalSummary(longTerm),
        "trade_plan": _tradePlan(f),
    }


def _signalSummary(score):
    return {
        "score_total": score.get("score_total"),
        "score_momentum": score.get("score_momentum"),
        "score_quality": score.get("score_quality"),
        "score_value": score.get("score_value"),
        "score_growth": score.get("score_growth"),
        "score_low_risk": score.get("score_low_risk"),
        "score_liquidity": score.get("score_liquidity"),
        "data_quality": score.get("data_quality"),
        "reasons": score.get("reasons", []),
        "risks": score.get("risks", []),
    }


def _tradePlan(feature):
    price = feature.get("close_price")
    if not price:
        return None
    ma20 = feature.get("ma20")
    ma60 = feature.get("ma60")
    anchors = [value for value in (ma20, ma60) if value and value < price]
    weak = (max(anchors) * 0.98) if anchors else price * 0.93
    risk = max(price - weak, price * 0.03)
    target = max(price + risk * 1.6, price * 1.05)
    return {
        "reference_price": round(price, 2),
        "scenario_target": round(target, 2),
        "weak_price": round(weak, 2),
        "note": "情境估算，非保證預測；需搭配量能與大盤風險。",
    }


def _industryContext(conn, feature):
    industry = getStockGroup(feature.get("symbol")) or "未分類"
    marketDate = feature.get("market_fundamental_date") or feature.get("trading_date")
    if not industry or not marketDate or industry == "未分類":
        return {"industry": industry, "missing_data": ["無產業分類或市場基準日"]}

    symbols = [
        row["symbol"]
        for row in conn.execute("SELECT symbol FROM stock_daily_features WHERE trading_date = ?", (marketDate,)).fetchall()
        if getStockGroup(row["symbol"]) == industry
    ]
    if not symbols:
        return {"industry": industry, "missing_data": ["同產業樣本不足"]}

    placeholders = ",".join("?" for _ in symbols)
    peers = conn.execute(
        f"""SELECT pe, pb, roe, net_margin, revenue_yoy
            FROM stock_daily_features
            WHERE trading_date = ? AND symbol IN ({placeholders})""",
        (marketDate, *symbols),
    ).fetchall()
    medians = {
        key: _median([row[key] for row in peers if row[key] is not None])
        for key in ("pe", "pb", "roe", "net_margin", "revenue_yoy")
    }
    return {
        "industry": industry,
        "peer_count": len(peers),
        "market_date": marketDate,
        "median": medians,
        "relative": _industryRelative(feature, medians),
    }


def _industryRelative(feature, medians):
    result = {}
    for key, label in (
        ("pe", "估值PE"),
        ("pb", "估值PB"),
        ("roe", "ROE"),
        ("net_margin", "淨利率"),
        ("revenue_yoy", "營收成長"),
    ):
        value = feature.get(key)
        median = medians.get(key)
        if value is None or median is None:
            result[key] = f"{label}缺資料"
            continue
        if key in ("pe", "pb"):
            result[key] = f"{label}{'高於' if value > median else '低於'}產業中位數"
        else:
            result[key] = f"{label}{'高於' if value > median else '低於'}產業中位數"
    return result


def _median(values):
    values = sorted(value for value in values if value is not None)
    if not values:
        return None
    mid = len(values) // 2
    if len(values) % 2:
        return round(values[mid], 2)
    return round((values[mid - 1] + values[mid]) / 2, 2)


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


def _appendFundamentalMissing(stock, feature):
    if stock["type"] == "ETF":
        stock["missing_data"].append("ETF 不適用個股 EPS/PE/PB/營收 YoY 等公司基本面欄位")
        return
    for key, label in (
        ("eps", "EPS"),
        ("pe", "PE"),
        ("pb", "PB"),
        ("dividend_yield", "殖利率"),
        ("revenue_yoy", "營收 YoY"),
        ("roe", "ROE"),
        ("debt_ratio", "負債比"),
        ("operating_cash_flow", "營業現金流"),
    ):
        if feature.get(key) is None:
            stock["missing_data"].append(f"{label} unavailable")


def _loads(value, fallback):
    try:
        return json.loads(value or json.dumps(fallback))
    except Exception:
        return fallback
