import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError
from datetime import datetime

from app.database import getConnection, getLatestMarketFeatureDate, getLatestRecommendationDate
from app.services.ai_context_service import buildGroundedContext, detectIntent
from app.services.market_summary_service import buildMarketSummaryData
from app.services.scoring_service import computeIntradayRecommendations
from app.services.stock_service import getStockName, isMarketOpen, resolveStockSymbol

logger = logging.getLogger(__name__)
_TOOL_CACHE = {}
_CACHE_TTL_SECONDS = 60


TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "resolve_stock_reference",
            "description": "解析使用者文字中的台股股票或 ETF 代碼、名稱，或判斷是否需要延續對話中的標的。",
            "strict": True,
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "使用者原始問題"},
                },
                "required": ["text"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_stock_snapshot",
            "description": "取得單一台股股票或 ETF 的即時報價、近期技術面、最新日資料、模型推薦與手動追蹤資訊。",
            "strict": True,
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "股票或 ETF 代碼，例如 2330、006208"},
                },
                "required": ["symbol"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_stock_snapshots",
            "description": "一次取得最多 3 檔台股股票或 ETF 的資料，用於比較不同標的。",
            "strict": True,
            "parameters": {
                "type": "object",
                "properties": {
                    "symbols": {
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 1,
                        "maxItems": 3,
                        "description": "股票或 ETF 代碼清單，例如 [\"006208\", \"2330\"]",
                    },
                },
                "required": ["symbols"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_market_summary",
            "description": "取得台股目前盤前、盤中、盤後或休市狀態、最新資料基準日、漲跌家數與推薦摘要。",
            "strict": True,
            "parameters": {
                "type": "object",
                "properties": {
                    "scope": {"type": "string", "enum": ["tw_market"], "description": "固定填 tw_market"},
                },
                "required": ["scope"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_recent_recommendations",
            "description": "取得系統最新推薦清單。盤中波段可使用即時推薦；長期推薦使用最新評分快照。",
            "strict": True,
            "parameters": {
                "type": "object",
                "properties": {
                    "strategy_type": {
                        "type": "string",
                        "enum": ["mixed", "swing", "long_term"],
                        "description": "mixed 為綜合推薦，swing 為波段，long_term 為長期",
                    },
                    "limit": {"type": "integer", "minimum": 1, "maximum": 5},
                },
                "required": ["strategy_type", "limit"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_user_watchlist",
            "description": "取得使用者我的最愛清單與最新收盤、事件風險。僅讀取資料，不會新增或移除最愛。",
            "strict": True,
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "minimum": 1, "maximum": 20},
                },
                "required": ["limit"],
                "additionalProperties": False,
            },
        },
    },
]


def shouldUseToolCalling(rawText, symbol=None):
    text = rawText or ""
    features = _textFeatures(text)
    if symbol:
        return (
            features["is_comparison"]
            or features["has_watchlist_request"]
            or features["has_recommendation_request"]
            or features["has_context_reference"]
            or features["has_market_request"]
        )

    return any((
        features["symbol_count"] >= 2,
        features["is_comparison"],
        features["has_watchlist_request"],
        features["has_recommendation_request"],
        features["has_context_reference"],
        features["has_market_request"],
        features["looks_like_open_ended_finance_question"],
    ))


def selectTools(rawText, symbol=None):
    intents = detectIntent(rawText)
    names = {"resolve_stock_reference"}
    text = rawText or ""
    features = _textFeatures(text)

    if symbol or any(intent in intents for intent in ("realtime", "technical", "fundamental", "risk")):
        names.add("get_stock_snapshot")
    if features["is_comparison"] or features["symbol_count"] >= 2:
        names.add("get_stock_snapshots")
    if "market" in intents or features["has_market_request"]:
        names.add("get_market_summary")
    if "recommendation" in intents or features["has_recommendation_request"] or features["has_context_reference"]:
        names.add("get_recent_recommendations")
    if features["has_watchlist_request"]:
        names.add("get_user_watchlist")

    selected = [tool for tool in TOOL_DEFINITIONS if tool["function"]["name"] in names]
    return selected[:5]


def executeToolCall(user, name, arguments):
    started = time.monotonic()
    cacheKey = _cacheKey(user, name, arguments)
    cached = _TOOL_CACHE.get(cacheKey)
    if cached and time.time() - cached["ts"] <= _CACHE_TTL_SECONDS:
        result = dict(cached["result"])
        result["tool_name"] = name
        result["elapsed_ms"] = 0
        result["cache"] = "hit"
        return json.dumps(result, ensure_ascii=False, default=str)

    try:
        if name == "resolve_stock_reference":
            result = _resolveStockReference(user, arguments.get("text", ""))
        elif name == "get_stock_snapshot":
            result = _getStockSnapshot(user, arguments.get("symbol"))
        elif name == "get_stock_snapshots":
            result = _getStockSnapshots(user, arguments.get("symbols", []))
        elif name == "get_market_summary":
            result = _getMarketSummary(user)
        elif name == "get_recent_recommendations":
            result = _getRecentRecommendations(
                arguments.get("strategy_type", "mixed"),
                arguments.get("limit", 5),
            )
        elif name == "get_user_watchlist":
            result = _getUserWatchlist(user, arguments.get("limit", 20))
        else:
            result = _error(f"unknown tool: {name}")
    except Exception as exc:
        logger.exception("AI tool 執行失敗：%s", name)
        result = _error(f"{name} failed: {exc.__class__.__name__}")

    result["tool_name"] = name
    result["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    result["cache"] = "miss"
    if name != "resolve_stock_reference":
        _TOOL_CACHE[cacheKey] = {"ts": time.time(), "result": dict(result)}
        _trimCache()
    return json.dumps(result, ensure_ascii=False, default=str)


def _resolveStockReference(user, text):
    from app.services.ai_context_service import extractExplicitSymbol
    from app.services.chat_service import resolveChatReference

    explicit = extractExplicitSymbol(text)
    symbol, session = resolveChatReference(user["id"], text, explicit)
    symbol = resolveStockSymbol(symbol) if symbol else None
    missing = [] if symbol else ["無法從文字或對話上下文解析股票/ETF 標的"]
    return {
        "as_of": _now(),
        "source": "local_symbol_resolver,chat_session",
        "symbol": symbol,
        "name": getStockName(symbol) if symbol else None,
        "session_focus_symbol": session.get("focus_symbol") if session else None,
        "missing_data": missing,
    }


def _getStockSnapshot(user, symbol):
    symbol = resolveStockSymbol(symbol)
    if not symbol:
        return _error("無法解析股票或 ETF 代碼", missing=["symbol"])

    context = buildGroundedContext(user, f"查 {symbol}", symbol)
    return {
        "as_of": _now(),
        "source": "twstock,TWSE OpenAPI,TPEx OpenAPI,SQLite",
        "symbol": symbol,
        "stock": context.get("stock"),
        "missing_data": context.get("missing_data", []),
    }


def _getStockSnapshots(user, symbols):
    items = []
    missing = []
    seen = set()
    normalized = []
    for rawSymbol in symbols or []:
        symbol = resolveStockSymbol(rawSymbol)
        if not symbol:
            missing.append(f"無法解析標的：{rawSymbol}")
            continue
        if symbol in seen:
            continue
        seen.add(symbol)
        normalized.append(symbol)
        if len(normalized) >= 3:
            break

    executor = ThreadPoolExecutor(max_workers=min(len(normalized), 3) or 1)
    try:
        futures = {executor.submit(_getStockSnapshot, user, symbol): symbol for symbol in normalized[:3]}
        try:
            for future in as_completed(futures, timeout=15):
                symbol = futures[future]
                try:
                    snapshot = future.result()
                    if snapshot.get("stock"):
                        items.append(snapshot.get("stock"))
                    missing.extend(snapshot.get("missing_data", []))
                except Exception as exc:
                    missing.append(f"{symbol} 查詢失敗：{exc.__class__.__name__}")
        except TimeoutError:
            missing.append("多檔比較工具逾時，僅回傳已取得資料")
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

    return {
        "as_of": _now(),
        "source": "twstock,TWSE OpenAPI,TPEx OpenAPI,SQLite",
        "stocks": items,
        "missing_data": missing,
    }


def _getMarketSummary(user):
    return {
        "as_of": _now(),
        "source": "SQLite,twstock realtime,TWSE/TPEx derived data",
        "market": buildMarketSummaryData(user["id"]),
        "missing_data": [],
    }


def _getRecentRecommendations(strategyType, limit):
    strategyType = strategyType if strategyType in ("mixed", "swing", "long_term") else "mixed"
    limit = min(max(int(limit or 5), 1), 5)

    rows = []
    source = "SQLite recommendation_snapshots"
    if strategyType == "swing" and isMarketOpen():
        rows = computeIntradayRecommendations("swing", limit=limit)
        source = "twstock realtime,SQLite latest features"

    if not rows:
        rows = _latestSnapshotRecommendations(strategyType, limit)

    return {
        "as_of": _now(),
        "source": source,
        "strategy_type": strategyType,
        "recommendations": rows,
        "missing_data": [] if rows else ["無最新推薦清單"],
    }


def _latestSnapshotRecommendations(strategyType, limit):
    strategySql = "" if strategyType == "mixed" else "AND r.strategy_type = ?"
    params = [] if strategyType == "mixed" else [strategyType]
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
                       f.eps, f.gross_margin, f.operating_margin, f.net_margin,
                       f.book_value_per_share, f.debt_ratio, f.current_ratio, f.roe, f.roa,
                       f.operating_cash_flow, f.investing_cash_flow, f.financing_cash_flow, f.free_cash_flow, f.cash_flow_date,
                       f.report_period,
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
        item["reasons"] = _loads(item.pop("reasons_json", "[]"), [])
        item["risks"] = _loads(item.pop("risk_flags_json", "[]"), [])
        item["event_flags"] = _loads(item.pop("event_flags_json", "[]"), [])
        item["event_notes"] = _loads(item.pop("event_notes_json", "[]"), [])
        items.append(item)
    return items


def _getUserWatchlist(user, limit):
    limit = min(max(int(limit or 20), 1), 20)
    conn = getConnection()
    try:
        rows = conn.execute(
            """SELECT w.symbol, f.trading_date, f.close_price, f.volume,
                      f.event_flags_json, f.event_notes_json
               FROM watchlists w
               LEFT JOIN stock_daily_features f
                 ON f.symbol = w.symbol
                AND f.trading_date = (
                    SELECT MAX(trading_date) FROM stock_daily_features WHERE symbol = w.symbol
                )
               WHERE w.user_id = ?
               ORDER BY w.created_at DESC
               LIMIT ?""",
            (user["id"], limit),
        ).fetchall()
    finally:
        conn.close()

    items = []
    for row in rows:
        item = dict(row)
        item["stock_name"] = getStockName(item["symbol"])
        item["event_flags"] = _loads(item.pop("event_flags_json", "[]"), [])
        item["event_notes"] = _loads(item.pop("event_notes_json", "[]"), [])
        items.append(item)

    return {
        "as_of": _now(),
        "source": "SQLite watchlists,stock_daily_features",
        "watchlist": items,
        "missing_data": [] if items else ["我的最愛清單目前沒有標的"],
    }


def _error(message, missing=None):
    return {
        "as_of": _now(),
        "source": "tool_error",
        "error": message,
        "missing_data": missing or [message],
    }


def _loads(value, fallback):
    try:
        return json.loads(value or json.dumps(fallback))
    except Exception:
        return fallback


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _textFeatures(text):
    normalized = str(text or "").strip()
    lower = normalized.lower()
    symbolCount = len(set(re.findall(r"\d{4,6}", normalized)))
    ordinals = (
        "第一", "第二", "第三", "第四", "第五",
        "第1", "第2", "第3", "第4", "第5",
        "1檔", "2檔", "3檔", "4檔", "5檔",
    )
    references = ("剛剛", "剛才", "上一檔", "這檔", "那檔", "它", "延續", "名單")
    comparisonTokens = ("比較", "相比", "相較", "哪個", "哪一個", "誰比較", "vs", "v.s", "還是", "跟", "和")
    watchlistTokens = ("我的最愛", "最愛", "自選", "觀察清單", "watchlist")
    recommendationTokens = ("推薦", "明牌", "名單", "哪檔", "哪一檔", "標的", "可以追", "能追", "上車")
    marketTokens = ("大盤", "台股", "市場", "盤勢", "加權", "櫃買", "今日摘要", "每日摘要", "今天怎麼看")
    financeQuestionTokens = ("怎麼看", "可以嗎", "適合嗎", "風險", "長投", "波段", "短線", "基本面", "技術面")

    return {
        "symbol_count": symbolCount,
        "is_comparison": symbolCount >= 2 or any(token in lower for token in comparisonTokens),
        "has_watchlist_request": any(token.lower() in lower for token in watchlistTokens),
        "has_recommendation_request": any(token in normalized for token in recommendationTokens),
        "has_context_reference": any(token in normalized for token in ordinals + references),
        "has_market_request": any(token in normalized for token in marketTokens),
        "looks_like_open_ended_finance_question": (
            bool(re.search(r"[?？嗎呢]$", normalized))
            and any(token in normalized for token in financeQuestionTokens)
        ),
    }


def _cacheKey(user, name, arguments):
    userScoped = name in ("get_user_watchlist", "get_stock_snapshot", "get_stock_snapshots")
    userPart = user.get("id") if userScoped else "global"
    return (
        userPart,
        name,
        json.dumps(arguments or {}, sort_keys=True, ensure_ascii=False),
    )


def _trimCache(maxItems=128):
    if len(_TOOL_CACHE) <= maxItems:
        return
    oldest = sorted(_TOOL_CACHE.items(), key=lambda item: item[1]["ts"])
    for key, _value in oldest[: len(_TOOL_CACHE) - maxItems]:
        _TOOL_CACHE.pop(key, None)
