import logging
import json
import os
import re
import time
from bisect import bisect_right
from datetime import datetime, timedelta
from html import unescape
from html.parser import HTMLParser

import httpx
import twstock

from app.config import (
    CASHFLOW_COVERAGE_BATCH_SIZE,
    CASHFLOW_COVERAGE_SLEEP_SECONDS,
    FINMIND_API_URL,
    FINMIND_CASHFLOW_ENABLED,
    FINMIND_PASSWORD,
    FINMIND_USER_ID,
    MOPS_MATERIAL_CACHE_TTL_SECONDS,
    MOPS_MATERIAL_ENABLED,
    MOPS_MATERIAL_LIMIT,
    MOPS_MATERIAL_MONTHS,
    TECHNICAL_COVERAGE_BATCH_SIZE,
    TECHNICAL_COVERAGE_SLEEP_SECONDS,
)
from app.database import getConnection, getLatestMarketFeatureDate

logger = logging.getLogger(__name__)

TWSE_BASE = "https://www.twse.com.tw"
TWSE_OPENAPI_BASE = "https://openapi.twse.com.tw"
TPEX_BASE = "https://www.tpex.org.tw"
MOPS_OV_BASE = "https://mopsov.twse.com.tw"
_httpClient = httpx.Client(timeout=30, headers={"User-Agent": "Mozilla/5.0"})
_HTTP_RETRY_ATTEMPTS = max(1, int(os.getenv("HTTP_RETRY_ATTEMPTS", "3")))
_HTTP_RETRY_BACKOFF_SECONDS = max(0.1, float(os.getenv("HTTP_RETRY_BACKOFF_SECONDS", "0.5")))
_REALTIME_CACHE_TTL_SECONDS = max(30, int(os.getenv("REALTIME_CACHE_TTL_SECONDS", "120")))
_REALTIME_CACHE_MAX_ITEMS = max(128, int(os.getenv("REALTIME_CACHE_MAX_ITEMS", "1024")))
_STOCK_CODES = {
    code: info
    for code, info in twstock.codes.items()
    if getattr(info, "type", "") in ("股票", "ETF") and 4 <= len(code) <= 6 and code.isdigit()
}
_NAME_TO_SYMBOL = {info.name: code for code, info in _STOCK_CODES.items()}
_SEARCH_INDEX = [
    (code, info.name, getattr(info, "group", ""), getattr(info, "market", ""))
    for code, info in _STOCK_CODES.items()
]
_REALTIME_CACHE = {}
_MARKET_OPEN_CACHE = {"ts": 0, "date": "", "open": False}
_MOPS_MATERIAL_CACHE = {}


class DataSourceError(RuntimeError):
    pass


def findLatestTradingDate():
    from datetime import date

    current = date.today()
    for _ in range(7):
        if current.weekday() >= 5:
            current -= timedelta(days=1)
            continue
        dateStr = current.strftime("%Y%m%d")
        try:
            data = _getJson(
                f"{TWSE_BASE}/exchangeReport/MI_INDEX?response=json&date={dateStr}&type=ALLBUT0999",
                source="TWSE latest trading date",
                expectedType=dict,
            )
            if data.get("stat") == "OK" and data.get("tables"):
                logger.info("找到最新交易日：%s", current.isoformat())
                return current
        except Exception:
            logger.exception("檢查交易日失敗：%s", dateStr)
        current -= timedelta(days=1)
    return None


def getStockMeta(symbol):
    return _STOCK_CODES.get(str(symbol))


def getStockName(symbol):
    info = getStockMeta(symbol)
    return info.name if info else str(symbol)


def getStockGroup(symbol):
    info = getStockMeta(symbol)
    return getattr(info, "group", "") if info else ""


def getStockType(symbol):
    info = getStockMeta(symbol)
    return getattr(info, "type", "") if info else ""


def searchStocks(query, limit=10):
    query = str(query or "").strip()
    if not query:
        return []

    matches = []
    for code, name, group, market in _SEARCH_INDEX:
        if query in code or query in name:
            matches.append({
                "symbol": code,
                "name": name,
                "group": group,
                "market": market,
            })
        if len(matches) >= limit:
            break
    return matches


def findStockSymbolInText(text):
    text = str(text or "").strip()
    if not text:
        return None

    digitMatches = re.findall(r"\d{4,6}", text)
    for match in digitMatches:
        symbol = resolveStockSymbol(match)
        if symbol:
            return symbol

    nameMatches = [
        (len(name), code)
        for code, name, _group, _market in _SEARCH_INDEX
        if name and len(name) >= 2 and name in text
    ]
    if not nameMatches:
        return None
    nameMatches.sort(reverse=True)
    return nameMatches[0][1]


def resolveStockSymbol(query):
    query = str(query or "").strip()
    if not query:
        return None
    if query.isdigit():
        return query if query in _STOCK_CODES else None
    if query in _NAME_TO_SYMBOL:
        return _NAME_TO_SYMBOL[query]

    exact = [item["symbol"] for item in searchStocks(query, limit=20) if item["name"] == query]
    if exact:
        return exact[0]
    fuzzy = searchStocks(query, limit=1)
    return fuzzy[0]["symbol"] if fuzzy else None


def isMarketOpen(now=None):
    now = now or datetime.now()
    if now.weekday() >= 5:
        return False
    minuteOfDay = now.hour * 60 + now.minute
    if not (9 * 60 <= minuteOfDay <= 13 * 60 + 30):
        return False
    return _hasCurrentRealtimeQuote(now)


def getRealtimeQuote(symbol):
    quotes = getRealtimeQuotes([symbol], useCache=False)
    symbol = resolveStockSymbol(symbol)
    return quotes.get(symbol) if symbol else None


def getRealtimeQuotes(symbols, useCache=True, cacheTtl=60, batchSize=120):
    normalized = []
    for symbol in symbols:
        resolved = resolveStockSymbol(symbol)
        if resolved and resolved not in normalized:
            normalized.append(resolved)
    if not normalized:
        return {}

    now = time.time()
    _trimRealtimeCache(now, maxItems=_REALTIME_CACHE_MAX_ITEMS, ttlSeconds=max(cacheTtl, _REALTIME_CACHE_TTL_SECONDS))
    results = {}
    pending = []

    for symbol in normalized:
        cached = _REALTIME_CACHE.get(symbol)
        if useCache and cached and now - cached["ts"] <= cacheTtl:
            results[symbol] = cached["quote"]
        else:
            pending.append(symbol)

    for index in range(0, len(pending), batchSize):
        batch = pending[index:index + batchSize]
        try:
            payload = _getRealtimePayload(batch, source="twstock realtime batch")
        except Exception:
            logger.exception("twstock 批次即時報價失敗：%s", batch[:5])
            continue

        for symbol in batch:
            quote = _parseRealtimePayload(symbol, payload.get(symbol) or {})
            if not quote:
                continue
            _REALTIME_CACHE[symbol] = {"ts": now, "quote": quote}
            results[symbol] = quote

    return results


def fetchTWSEDailyQuotes(dateStr=None):
    if not dateStr:
        dateStr = datetime.now().strftime("%Y%m%d")
    url = f"{TWSE_BASE}/exchangeReport/MI_INDEX?response=json&date={dateStr}&type=ALLBUT0999"
    try:
        data = _getJson(url, source="TWSE daily quotes", expectedType=dict)
        records = []
        if data.get("stat") != "OK":
            logger.warning("TWSE 該日無資料：%s (stat=%s)", dateStr, data.get("stat"))
            return records

        stockTable = None
        for table in data.get("tables", []):
            if "每日收盤行情" in table.get("title", ""):
                stockTable = table
                break
        if not stockTable:
            _warnUnexpectedShape("TWSE daily quotes", "missing table title contains 每日收盤行情")
            return records

        for row in stockTable.get("data", []):
            if len(row) <= 8:
                _warnUnexpectedShape("TWSE daily quotes", f"row too short: {row[:3]}")
                continue
            symbol = row[0].strip()
            if symbol not in _STOCK_CODES:
                continue
            closePrice = _toFloat(row[8])
            if closePrice is None:
                continue
            records.append({
                "symbol": symbol,
                "name": getStockName(symbol),
                "close_price": closePrice,
                "volume": _toInt(row[2]) or 0,
            })
        logger.info("TWSE 抓取完成：%d 檔（日期 %s）", len(records), dateStr)
        return records
    except Exception:
        logger.exception("TWSE 每日行情抓取失敗")
        return []


def fetchTPExDailyQuotes(dateStr=None):
    if not dateStr:
        now = datetime.now()
        dateStr = f"{now.year - 1911}/{now.month:02d}/{now.day:02d}"
    url = f"{TPEX_BASE}/web/stock/aftertrading/otc_quotes_no1430/stk_wn1430_result.php?l=zh-tw&d={dateStr}&se=EW"
    try:
        data = _getJson(url, source="TPEx daily quotes", expectedType=dict)
        records = []
        stockTable = None
        for table in data.get("tables", []):
            if "收盤行情" in table.get("title", ""):
                stockTable = table
                break
        if not stockTable:
            _warnUnexpectedShape("TPEx daily quotes", "missing table title contains 收盤行情")
            return records

        for row in stockTable.get("data", []):
            if len(row) <= 7:
                _warnUnexpectedShape("TPEx daily quotes", f"row too short: {row[:3]}")
                continue
            symbol = str(row[0]).strip()
            if symbol not in _STOCK_CODES:
                continue
            closePrice = _toFloat(row[2])
            if closePrice is None:
                continue
            records.append({
                "symbol": symbol,
                "name": getStockName(symbol),
                "close_price": closePrice,
                "volume": _toInt(row[7]) or 0,
            })
        logger.info("TPEx 抓取完成：%d 檔", len(records))
        return records
    except Exception:
        logger.exception("TPEx 每日行情抓取失敗")
        return []


def fetchTWSEPERatio(dateStr=None):
    del dateStr
    url = "https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL"
    try:
        data = _getJson(url, source="TWSE PE/PB", expectedType=list)
        result = {}
        for row in data:
            if not isinstance(row, dict):
                _warnUnexpectedShape("TWSE PE/PB", "row is not object")
                continue
            symbol = str(row.get("Code", "")).strip()
            if not symbol:
                continue
            result[symbol] = {
                "dividend_yield": _toFloat(row.get("DividendYield")),
                "pe": _toFloat(row.get("PEratio")),
                "pb": _toFloat(row.get("PBratio")),
            }
        logger.info("TWSE PE/PB 抓取完成：%d 檔", len(result))
        return result
    except Exception:
        logger.exception("TWSE PE/PB 抓取失敗")
        return {}


def fetchTPEXPERatio():
    url = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_peratio_analysis"
    try:
        data = _getJson(url, source="TPEx PE/PB", expectedType=list)
        result = {}
        for row in data:
            if not isinstance(row, dict):
                _warnUnexpectedShape("TPEx PE/PB", "row is not object")
                continue
            symbol = str(row.get("SecuritiesCompanyCode", "")).strip()
            if not symbol:
                continue
            result[symbol] = {
                "dividend_yield": _toFloat(row.get("YieldRatio")),
                "pe": _toFloat(row.get("PriceEarningRatio")),
                "pb": _toFloat(row.get("PriceBookRatio")),
            }
        logger.info("TPEx PE/PB 抓取完成：%d 檔", len(result))
        return result
    except Exception:
        logger.exception("TPEx PE/PB 抓取失敗")
        return {}


def fetchRevenueYoY():
    url = "https://openapi.twse.com.tw/v1/opendata/t187ap05_L"
    try:
        data = _getJson(url, source="TWSE revenue YoY", expectedType=list)
        result = {}
        for row in data:
            if not isinstance(row, dict):
                _warnUnexpectedShape("TWSE revenue YoY", "row is not object")
                continue
            symbol = str(row.get("公司代號", "")).strip()
            if not symbol:
                continue
            result[symbol] = {
                "revenue_yoy": _toFloat(row.get("營業收入-去年同月增減(%)")),
                "industry": str(row.get("產業別", "")).strip(),
            }
        logger.info("月營收 YoY 抓取完成：%d 檔", len(result))
        return result
    except Exception:
        logger.exception("月營收 YoY 抓取失敗")
        return {}


def fetchFinancialMetrics():
    result = {}
    incomeEndpoints = [
        (f"{TWSE_OPENAPI_BASE}/v1/opendata/t187ap06_L_ci", "TWSE income ci"),
        (f"{TWSE_OPENAPI_BASE}/v1/opendata/t187ap06_L_mim", "TWSE income mim"),
        (f"{TWSE_OPENAPI_BASE}/v1/opendata/t187ap06_L_basi", "TWSE income basi"),
        (f"{TWSE_OPENAPI_BASE}/v1/opendata/t187ap06_L_fh", "TWSE income fh"),
        (f"{TWSE_OPENAPI_BASE}/v1/opendata/t187ap06_L_ins", "TWSE income ins"),
        (f"{TWSE_OPENAPI_BASE}/v1/opendata/t187ap06_L_bd", "TWSE income bd"),
        (f"{TPEX_BASE}/openapi/v1/mopsfin_t187ap06_O_ci", "TPEx income ci"),
        (f"{TPEX_BASE}/openapi/v1/mopsfin_t187ap06_O_mim", "TPEx income mim"),
        (f"{TPEX_BASE}/openapi/v1/mopsfin_t187ap06_O_basi", "TPEx income basi"),
        (f"{TPEX_BASE}/openapi/v1/mopsfin_t187ap06_O_fh", "TPEx income fh"),
        (f"{TPEX_BASE}/openapi/v1/mopsfin_t187ap06_O_ins", "TPEx income ins"),
        (f"{TPEX_BASE}/openapi/v1/mopsfin_t187ap06_O_bd", "TPEx income bd"),
    ]
    balanceEndpoints = [
        (f"{TWSE_OPENAPI_BASE}/v1/opendata/t187ap07_L_ci", "TWSE balance ci"),
        (f"{TWSE_OPENAPI_BASE}/v1/opendata/t187ap07_L_mim", "TWSE balance mim"),
        (f"{TWSE_OPENAPI_BASE}/v1/opendata/t187ap07_L_basi", "TWSE balance basi"),
        (f"{TWSE_OPENAPI_BASE}/v1/opendata/t187ap07_L_fh", "TWSE balance fh"),
        (f"{TWSE_OPENAPI_BASE}/v1/opendata/t187ap07_L_ins", "TWSE balance ins"),
        (f"{TWSE_OPENAPI_BASE}/v1/opendata/t187ap07_L_bd", "TWSE balance bd"),
        (f"{TPEX_BASE}/openapi/v1/mopsfin_t187ap07_O_ci", "TPEx balance ci"),
        (f"{TPEX_BASE}/openapi/v1/mopsfin_t187ap07_O_mim", "TPEx balance mim"),
        (f"{TPEX_BASE}/openapi/v1/mopsfin_t187ap07_O_basi", "TPEx balance basi"),
        (f"{TPEX_BASE}/openapi/v1/mopsfin_t187ap07_O_fh", "TPEx balance fh"),
        (f"{TPEX_BASE}/openapi/v1/mopsfin_t187ap07_O_ins", "TPEx balance ins"),
        (f"{TPEX_BASE}/openapi/v1/mopsfin_t187ap07_O_bd", "TPEx balance bd"),
    ]

    for url, source in incomeEndpoints + balanceEndpoints:
        try:
            data = _getJson(
                url,
                source=source,
                expectedType=list,
                follow_redirects=True,
            )
            count = 0
            for row in data:
                if not isinstance(row, dict):
                    _warnUnexpectedShape(source, "row is not object")
                    continue
                symbol = str(row.get("公司代號") or row.get("SecuritiesCompanyCode") or "").strip()
                if not symbol or len(symbol) != 4:
                    continue
                if "t187ap06" in url:
                    _mergeFinancialMetric(result, symbol, _extractIncomeMetrics(row))
                else:
                    _mergeFinancialMetric(result, symbol, _extractBalanceMetrics(row))
                count += 1
            logger.info("%s 抓取完成：%d 檔", source, count)
        except Exception:
            logger.exception("%s 抓取失敗", source)
    return {symbol: _sanitizeFinancialMetrics(item) for symbol, item in result.items()}


def _mergeFinancialMetric(result, symbol, updates):
    if not updates:
        return
    item = result.setdefault(symbol, {})
    currentRank = _reportPeriodRank(item.get("report_period"))
    updateRank = _reportPeriodRank(updates.get("report_period"))
    newerPeriod = updateRank > currentRank
    for key, value in updates.items():
        if key == "report_period":
            if value and (newerPeriod or not item.get(key)):
                item[key] = value
            continue
        if value is None:
            continue
        if newerPeriod or item.get(key) is None:
            item[key] = value


def _extractIncomeMetrics(row):
    revenue = _toFloat(row.get("營業收入") or row.get("收益"))
    grossProfit = _toFloat(row.get("營業毛利（毛損）淨額") or row.get("營業毛利（毛損）"))
    operatingProfit = _toFloat(row.get("營業利益（損失）") or row.get("營業利益"))
    netIncome = _toFloat(
        row.get("本期淨利（淨損）")
        or row.get("本期稅後淨利（淨損）")
        or row.get("繼續營業單位本期淨利（淨損）")
        or row.get("淨利（損）歸屬於母公司業主")
    )
    return {
        "eps": _toFloat(row.get("基本每股盈餘（元）") or row.get("基本每股盈餘(元)") or row.get("基本每股盈餘")),
        "gross_margin": _boundedPct(_ratioPct(grossProfit, revenue), -100, 100),
        "operating_margin": _boundedPct(_ratioPct(operatingProfit, revenue), -100, 100),
        "net_margin": _boundedPct(_ratioPct(netIncome, revenue), -100, 100),
        "net_income": netIncome,
        "report_period": _extractReportPeriod(row),
    }


def _extractBalanceMetrics(row):
    assetsTotal = _toFloat(row.get("資產總額") or row.get("資產總計"))
    liabilitiesTotal = _toFloat(row.get("負債總額") or row.get("負債總計"))
    equityTotal = _toFloat(
        row.get("權益總額")
        or row.get("歸屬於母公司業主之權益合計")
        or row.get("歸屬於母公司業主之權益")
    )
    currentAssets = _toFloat(row.get("流動資產"))
    currentLiabilities = _toFloat(row.get("流動負債"))
    return {
        "assets_total": assetsTotal,
        "liabilities_total": liabilitiesTotal,
        "equity_total": equityTotal,
        "current_assets": currentAssets,
        "current_liabilities": currentLiabilities,
        "book_value_per_share": _boundedValue(_toFloat(row.get("每股參考淨值")), 0, 100000),
        "debt_ratio": _boundedPct(_ratioPct(liabilitiesTotal, assetsTotal), 0, 200),
        "current_ratio": _boundedPct(_ratioPct(currentAssets, currentLiabilities), 0, 2000),
        "report_period": _extractReportPeriod(row),
    }


def _sanitizeFinancialMetrics(item):
    data = dict(item)
    netIncome = data.get("net_income")
    equityTotal = data.get("equity_total")
    assetsTotal = data.get("assets_total")
    data["eps"] = _boundedValue(data.get("eps"), -1000, 1000)
    data["gross_margin"] = _boundedPct(data.get("gross_margin"), -100, 100)
    data["operating_margin"] = _boundedPct(data.get("operating_margin"), -100, 100)
    data["net_margin"] = _boundedPct(data.get("net_margin"), -100, 100)
    data["debt_ratio"] = _boundedPct(data.get("debt_ratio"), 0, 200)
    data["current_ratio"] = _boundedPct(data.get("current_ratio"), 0, 2000)
    data["book_value_per_share"] = _boundedValue(data.get("book_value_per_share"), 0, 100000)
    data["assets_total"] = _boundedValue(assetsTotal, 0, 10**15)
    data["liabilities_total"] = _boundedValue(data.get("liabilities_total"), 0, 10**15)
    data["equity_total"] = _boundedValue(equityTotal, -10**15, 10**15)
    data["current_assets"] = _boundedValue(data.get("current_assets"), 0, 10**15)
    data["current_liabilities"] = _boundedValue(data.get("current_liabilities"), 0, 10**15)
    data["roe"] = _boundedPct(_ratioPct(netIncome, equityTotal), -200, 200)
    data["roa"] = _boundedPct(_ratioPct(netIncome, assetsTotal), -100, 100)
    data.pop("net_income", None)
    return data


def _extractReportPeriod(row):
    year = str(row.get("年度") or row.get("Year") or "").strip()
    quarter = str(row.get("季別") or row.get("Season") or "").strip()
    if not year or not quarter:
        return ""
    return f"{year}Q{quarter}"


def _reportPeriodRank(value):
    if not value or "Q" not in value:
        return -1
    year, quarter = value.split("Q", 1)
    try:
        return int(year) * 10 + int(quarter)
    except ValueError:
        return -1


def fetchMarketEventFlags():
    events = {}

    def add(symbol, flag, note):
        symbol = str(symbol or "").strip()
        if len(symbol) != 4 or not symbol.isdigit():
            return
        item = events.setdefault(symbol, {"flags": set(), "notes": []})
        item["flags"].add(flag)
        if note and note not in item["notes"]:
            item["notes"].append(note[:80])

    endpoints = [
        (f"{TWSE_OPENAPI_BASE}/v1/announcement/notice", "Code", "attention", "上市注意股"),
        (f"{TWSE_OPENAPI_BASE}/v1/announcement/punish", "Code", "disposition", "上市處置股"),
        (f"{TWSE_OPENAPI_BASE}/v1/exchangeReport/TWTAWU", "Code", "halt", "上市暫停交易"),
        (f"{TPEX_BASE}/openapi/v1/tpex_trading_warning_information", "SecuritiesCompanyCode", "attention", "上櫃注意股"),
        (f"{TPEX_BASE}/openapi/v1/tpex_disposal_information", "SecuritiesCompanyCode", "disposition", "上櫃處置股"),
        (f"{TPEX_BASE}/openapi/v1/tpex_spendi_today", "SecuritiesCompanyCode", "halt", "上櫃暫停交易"),
    ]

    for url, codeKey, flag, label in endpoints:
        try:
            data = _getJson(
                url,
                source=label,
                expectedType=list,
                follow_redirects=True,
            )
            count = 0
            for row in data:
                if not isinstance(row, dict):
                    _warnUnexpectedShape(label, "row is not object")
                    continue
                symbol = row.get(codeKey)
                if not symbol:
                    continue
                reason = (
                    row.get("TradingInfoForAttention")
                    or row.get("TradingInformation")
                    or row.get("ReasonsOfDisposition")
                    or row.get("DispositionReasons")
                    or row.get("Name")
                    or row.get("CompanyName")
                    or ""
                )
                add(symbol, flag, f"{label}: {reason}".strip())
                count += 1
            logger.info("%s 事件資料抓取完成：%d 筆", label, count)
        except Exception:
            logger.exception("%s 事件資料抓取失敗", label)

    return {
        symbol: {
            "flags": sorted(item["flags"]),
            "notes": item["notes"][:3],
        }
        for symbol, item in events.items()
    }


def getRecentMaterialEvents(symbol, months=None, limit=None, useCache=True):
    symbol = resolveStockSymbol(symbol)
    if not symbol or not MOPS_MATERIAL_ENABLED:
        return {"items": [], "source": "MOPS", "missing_data": ["MOPS 重大訊息補強未啟用"]}

    months = int(months or MOPS_MATERIAL_MONTHS)
    limit = int(limit or MOPS_MATERIAL_LIMIT)
    cacheKey = (symbol, months, limit)
    now = time.time()
    cached = _MOPS_MATERIAL_CACHE.get(cacheKey)
    if useCache and cached and now - cached["ts"] <= MOPS_MATERIAL_CACHE_TTL_SECONDS:
        return cached["data"]

    result = fetchMopsMaterialEvents(symbol, months=months, limit=limit)
    _MOPS_MATERIAL_CACHE[cacheKey] = {"ts": now, "data": result}
    return result


def fetchMopsMaterialEvents(symbol, months=2, limit=3):
    symbol = resolveStockSymbol(symbol)
    if not symbol:
        return {"items": [], "source": "MOPS", "missing_data": ["查無股票代碼"]}

    items = []
    errors = []
    sourceUrls = []
    for rocYear, month in _recentRocYearMonths(months):
        url = _mopsMaterialUrl(symbol, rocYear, month)
        sourceUrls.append(url)
        try:
            html = _getText(url, source=f"MOPS material {symbol} {rocYear}/{month}")
            parsed = _parseMopsMaterialHtml(html, symbol)
            items.extend(parsed)
        except Exception:
            logger.exception("MOPS 重大訊息抓取失敗：%s %s/%s", symbol, rocYear, month)
            errors.append(f"MOPS {rocYear}/{month:02d} 重大訊息暫時不可用")

    deduped = {}
    for item in items:
        key = (item.get("date"), item.get("time"), item.get("title"))
        deduped[key] = item
    items = sorted(deduped.values(), key=lambda item: (item.get("date") or "", item.get("time") or ""), reverse=True)
    for item in items:
        item["category"] = _classifyMaterialTitle(item.get("title", ""))
    result = {
        "items": items[:limit],
        "source": "MOPS 重大訊息",
        "source_url": sourceUrls[0] if sourceUrls else "",
        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "missing_data": errors[:2],
    }
    if not result["items"] and not result["missing_data"]:
        result["missing_data"] = ["近月 MOPS 查無重大訊息"]
    return result


def _mopsMaterialUrl(symbol, rocYear, month):
    params = (
        "encodeURIComponent=1&step=1&firstin=1&off=1"
        "&queryName=co_id&inpuType=co_id&TYPEK=all"
        f"&co_id={symbol}&year={rocYear}&month={month:02d}"
    )
    return f"{MOPS_OV_BASE}/mops/web/ajax_t05st01?{params}"


def _recentRocYearMonths(monthCount, now=None):
    now = now or datetime.now()
    year = now.year
    month = now.month
    result = []
    for _ in range(max(1, int(monthCount))):
        result.append((year - 1911, month))
        month -= 1
        if month <= 0:
            month = 12
            year -= 1
    return result


def _parseMopsMaterialHtml(html, symbol=None):
    parser = _MopsMaterialParser()
    parser.feed(html or "")
    items = []
    for row in parser.rows:
        if len(row) < 5:
            continue
        rowSymbol = _cleanText(row[0])
        if symbol and rowSymbol != str(symbol):
            continue
        dateText = _normalizeRocDate(row[2])
        title = _cleanText(row[4])
        if not dateText or not title:
            continue
        items.append({
            "symbol": rowSymbol,
            "name": _cleanText(row[1]),
            "date": dateText,
            "time": _cleanText(row[3]),
            "title": title[:120],
        })
    return items


class _MopsMaterialParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.inTargetTable = False
        self.inRow = False
        self.inCell = False
        self.currentCell = []
        self.currentRow = []
        self.headers = []
        self.rows = []

    def handle_starttag(self, tag, attrs):
        attrsDict = dict(attrs)
        if tag == "table" and "hasBorder" in attrsDict.get("class", ""):
            self.inTargetTable = True
        if not self.inTargetTable:
            return
        if tag == "tr":
            self.inRow = True
            self.currentRow = []
        elif tag in ("td", "th") and self.inRow:
            self.inCell = True
            self.currentCell = []

    def handle_endtag(self, tag):
        if not self.inTargetTable:
            return
        if tag in ("td", "th") and self.inCell:
            self.currentRow.append(_cleanText("".join(self.currentCell)))
            self.currentCell = []
            self.inCell = False
        elif tag == "tr" and self.inRow:
            if self.currentRow:
                if "公司代號" in self.currentRow:
                    self.headers = self.currentRow
                else:
                    self.rows.append(self.currentRow)
            self.currentRow = []
            self.inRow = False
        elif tag == "table":
            self.inTargetTable = False

    def handle_data(self, data):
        if self.inTargetTable and self.inCell:
            self.currentCell.append(data)


def _normalizeRocDate(value):
    text = _cleanText(value)
    match = re.search(r"(\d{2,3})/(\d{1,2})/(\d{1,2})", text)
    if not match:
        return ""
    year = int(match.group(1)) + 1911
    month = int(match.group(2))
    day = int(match.group(3))
    return f"{year:04d}-{month:02d}-{day:02d}"


def _cleanText(value):
    text = unescape(str(value or "")).replace("\xa0", " ")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _classifyMaterialTitle(title):
    title = str(title or "")
    if any(keyword in title for keyword in ("營收", "收入")):
        return "revenue"
    if any(keyword in title for keyword in ("董事會", "決議", "股利", "配息", "除息", "除權")):
        return "board"
    if any(keyword in title for keyword in ("法說", "法人說明", "業績發表")):
        return "investor_conference"
    if any(keyword in title for keyword in ("取得", "處分", "投資", "增資", "固定收益證券")):
        return "investment"
    if any(keyword in title for keyword in ("訴訟", "裁罰", "違反", "損失", "停工", "資安")):
        return "risk"
    if any(keyword in title for keyword in ("財務報告", "每股盈餘", "自結", "損益")):
        return "financial"
    if any(keyword in title for keyword in ("股東會", "股東常會", "改選", "董事", "監察")):
        return "governance"
    return "other"


def calculateMA(prices, period):
    if len(prices) < period:
        return None
    return round(sum(prices[-period:]) / period, 2)


def calculateRSI(prices, period=14):
    if len(prices) < period + 1:
        return None
    deltas = [prices[i] - prices[i - 1] for i in range(1, len(prices))]
    recent = deltas[-period:]
    gains = [delta for delta in recent if delta > 0]
    losses = [-delta for delta in recent if delta < 0]
    avgGain = sum(gains) / period if gains else 0
    avgLoss = sum(losses) / period if losses else 0.001
    rs = avgGain / avgLoss
    return round(100 - (100 / (1 + rs)), 2)


def calculateMACD(prices):
    if len(prices) < 26:
        return None
    ema12 = _ema(prices, 12)
    ema26 = _ema(prices, 26)
    return round(ema12 - ema26, 4)


def getRecentTechnicalSnapshot(symbol, days=90):
    symbol = resolveStockSymbol(symbol)
    if not symbol:
        return {}

    dbRows = _getStoredTechnicalRows(symbol, days)
    if len(dbRows) >= 60:
        prices = [row["close_price"] for row in dbRows if row.get("close_price")]
        return _buildTechnicalSnapshot(prices, "sqlite")

    try:
        startDate = datetime.now() - timedelta(days=180)
        rows = _retryCall(
            f"twstock technical {symbol}",
            lambda: twstock.Stock(symbol).fetch_from(startDate.year, startDate.month),
        )
    except Exception:
        logger.exception("近期技術資料抓取失敗：%s", symbol)
        if dbRows:
            prices = [row["close_price"] for row in dbRows if row.get("close_price")]
            return _buildTechnicalSnapshot(prices, "sqlite_partial")
        return {}

    rows = [row for row in rows[-days:] if row.close]
    prices = [row.close for row in rows]
    if not prices:
        if dbRows:
            prices = [row["close_price"] for row in dbRows if row.get("close_price")]
            return _buildTechnicalSnapshot(prices, "sqlite_partial")
        return {}

    return _buildTechnicalSnapshot(prices, "twstock")


def _getStoredTechnicalRows(symbol, days):
    conn = getConnection()
    try:
        rows = conn.execute(
            """SELECT trading_date, close_price
               FROM stock_daily_features
               WHERE symbol = ? AND close_price IS NOT NULL
               ORDER BY trading_date DESC
               LIMIT ?""",
            (symbol, days),
        ).fetchall()
    finally:
        conn.close()
    return [dict(row) for row in reversed(rows)]


def _buildTechnicalSnapshot(prices, source):
    return {
        "ma5": calculateMA(prices, 5),
        "ma20": calculateMA(prices, 20),
        "ma60": calculateMA(prices, 60),
        "rsi": calculateRSI(prices),
        "macd": calculateMACD(prices),
        "technical_days": len(prices),
        "technical_source": source,
    }


def saveDailyFeatures(tradingDate, records, peData=None, revenueData=None, financialData=None, eventData=None):
    if not _isWeekdayDate(tradingDate):
        logger.warning("拒絕寫入非交易日資料：%s", tradingDate)
        return
    peData = peData or {}
    revenueData = revenueData or {}
    financialData = financialData or {}
    eventData = eventData or {}
    conn = getConnection()
    try:
        for record in records:
            symbol = record["symbol"]
            pe = peData.get(symbol, {})
            revenue = revenueData.get(symbol, {})
            financial = financialData.get(symbol, {})
            events = eventData.get(symbol, {})
            conn.execute(
                """INSERT OR REPLACE INTO stock_daily_features
                   (trading_date, symbol, close_price, volume, pe, pb, dividend_yield,
                    revenue_yoy, eps, gross_margin, operating_margin, net_margin,
                    assets_total, liabilities_total, equity_total,
                    current_assets, current_liabilities, book_value_per_share,
                    debt_ratio, current_ratio, roe, roa, report_period,
                    event_flags_json, event_notes_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    tradingDate,
                    symbol,
                    record["close_price"],
                    record["volume"],
                    pe.get("pe"),
                    pe.get("pb"),
                    pe.get("dividend_yield"),
                    revenue.get("revenue_yoy"),
                    financial.get("eps"),
                    financial.get("gross_margin"),
                    financial.get("operating_margin"),
                    financial.get("net_margin"),
                    financial.get("assets_total"),
                    financial.get("liabilities_total"),
                    financial.get("equity_total"),
                    financial.get("current_assets"),
                    financial.get("current_liabilities"),
                    financial.get("book_value_per_share"),
                    financial.get("debt_ratio"),
                    financial.get("current_ratio"),
                    financial.get("roe"),
                    financial.get("roa"),
                    financial.get("report_period"),
                    json.dumps(events.get("flags", []), ensure_ascii=False),
                    json.dumps(events.get("notes", []), ensure_ascii=False),
                ),
            )
        conn.commit()
        logger.info("已寫入 %d 筆每日特徵", len(records))
    finally:
        conn.close()


def refreshFeatureEnhancements(tradingDate):
    financialData = fetchFinancialMetrics()
    eventData = fetchMarketEventFlags()
    conn = getConnection()
    try:
        symbols = conn.execute(
            "SELECT symbol FROM stock_daily_features WHERE trading_date = ?",
            (tradingDate,),
        ).fetchall()
        updated = 0
        for row in symbols:
            symbol = row["symbol"]
            financial = financialData.get(symbol, {})
            events = eventData.get(symbol, {})
            conn.execute(
                """UPDATE stock_daily_features
                   SET eps = COALESCE(?, eps),
                       gross_margin = COALESCE(?, gross_margin),
                       operating_margin = COALESCE(?, operating_margin),
                       net_margin = COALESCE(?, net_margin),
                       assets_total = COALESCE(?, assets_total),
                       liabilities_total = COALESCE(?, liabilities_total),
                       equity_total = COALESCE(?, equity_total),
                       current_assets = COALESCE(?, current_assets),
                       current_liabilities = COALESCE(?, current_liabilities),
                       book_value_per_share = COALESCE(?, book_value_per_share),
                       debt_ratio = COALESCE(?, debt_ratio),
                       current_ratio = COALESCE(?, current_ratio),
                       roe = COALESCE(?, roe),
                       roa = COALESCE(?, roa),
                       report_period = COALESCE(NULLIF(?, ''), report_period),
                       event_flags_json = ?,
                       event_notes_json = ?
                   WHERE trading_date = ? AND symbol = ?""",
                (
                    financial.get("eps"),
                    financial.get("gross_margin"),
                    financial.get("operating_margin"),
                    financial.get("net_margin"),
                    financial.get("assets_total"),
                    financial.get("liabilities_total"),
                    financial.get("equity_total"),
                    financial.get("current_assets"),
                    financial.get("current_liabilities"),
                    financial.get("book_value_per_share"),
                    financial.get("debt_ratio"),
                    financial.get("current_ratio"),
                    financial.get("roe"),
                    financial.get("roa"),
                    financial.get("report_period") or "",
                    json.dumps(events.get("flags", []), ensure_ascii=False),
                    json.dumps(events.get("notes", []), ensure_ascii=False),
                    tradingDate,
                    symbol,
                ),
            )
            updated += 1
        conn.commit()
        logger.info("已刷新 %d 檔財報與事件指標", updated)
    finally:
        conn.close()


def enrichCashFlowForSymbol(symbol):
    symbol = resolveStockSymbol(symbol)
    if not symbol or not FINMIND_CASHFLOW_ENABLED:
        return None

    conn = getConnection()
    try:
        row = conn.execute(
            """SELECT trading_date, cash_flow_date, operating_cash_flow, free_cash_flow
               FROM stock_daily_features
               WHERE symbol = ? ORDER BY trading_date DESC LIMIT 1""",
            (symbol,),
        ).fetchone()
        if not row:
            return None
        if row["cash_flow_date"] and row["operating_cash_flow"] is not None:
            return dict(row)
    finally:
        conn.close()

    cashflow = fetchFinMindCashFlow(symbol)
    if not cashflow:
        return None
    if cashflow.get("missing_data"):
        return cashflow

    conn = getConnection()
    try:
        conn.execute(
            """UPDATE stock_daily_features
               SET operating_cash_flow = COALESCE(?, operating_cash_flow),
                   investing_cash_flow = COALESCE(?, investing_cash_flow),
                   financing_cash_flow = COALESCE(?, financing_cash_flow),
                   free_cash_flow = COALESCE(?, free_cash_flow),
                   cash_flow_date = COALESCE(NULLIF(?, ''), cash_flow_date)
               WHERE symbol = ? AND trading_date = (
                   SELECT MAX(trading_date) FROM stock_daily_features WHERE symbol = ?
               )""",
            (
                cashflow.get("operating_cash_flow"),
                cashflow.get("investing_cash_flow"),
                cashflow.get("financing_cash_flow"),
                cashflow.get("free_cash_flow"),
                cashflow.get("cash_flow_date") or "",
                symbol,
                symbol,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return cashflow


def fetchFinMindCashFlow(symbol):
    symbol = resolveStockSymbol(symbol)
    if not symbol or not FINMIND_CASHFLOW_ENABLED:
        return None

    params = {
        "dataset": "TaiwanCashFlowsStatement",
        "data_id": symbol,
        "date": "2020-01-01",
    }
    if FINMIND_USER_ID and FINMIND_PASSWORD:
        params["user_id"] = FINMIND_USER_ID
        params["password"] = FINMIND_PASSWORD

    try:
        response = _httpClient.get(FINMIND_API_URL, params=params, follow_redirects=True)
        response.raise_for_status()
        payload = response.json()
        rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            return None
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 429:
            logger.warning("FinMind 現金流達到速率限制：%s", symbol)
            return {
                "missing_data": ["FinMind 現金流暫時超過速率限制(429)，請稍後再試"],
                "rate_limited": True,
            }
        logger.exception("FinMind 現金流資料 HTTP 失敗：%s", symbol)
        return {
            "missing_data": [f"FinMind 現金流 HTTP {exc.response.status_code}"],
        }
    except Exception:
        logger.exception("FinMind 現金流資料抓取失敗：%s", symbol)
        return {
            "missing_data": ["FinMind 現金流資料暫時不可用"],
        }

    latest = {}
    latestDate = ""
    for row in rows:
        if not isinstance(row, dict):
            continue
        if str(row.get("stock_id", "")).strip() != symbol:
            continue
        rowDate = str(row.get("date") or "").strip()
        if not rowDate:
            continue
        if rowDate > latestDate:
            latestDate = rowDate
            latest = {}
        if rowDate != latestDate:
            continue
        latest[str(row.get("type") or "").strip()] = _toFloat(row.get("value"))

    if not latestDate:
        return {
            "missing_data": ["FinMind 現金流查無最新資料"],
        }

    operating = (
        latest.get("CashProvidedByOperatingActivities")
        or latest.get("CashFlowsFromOperatingActivities")
        or latest.get("NetCashInflowFromOperatingActivities")
    )
    investing = latest.get("CashProvidedByInvestingActivities")
    financing = (
        latest.get("CashProvidedByFinancingActivities")
        or latest.get("CashFlowsProvidedFromFinancingActivities")
    )
    capex = latest.get("PropertyAndPlantAndEquipment")
    freeCashFlow = None
    if operating is not None:
        freeCashFlow = operating + (capex or 0)

    return {
        "cash_flow_date": latestDate,
        "operating_cash_flow": _boundedValue(operating, -10**16, 10**16),
        "investing_cash_flow": _boundedValue(investing, -10**16, 10**16),
        "financing_cash_flow": _boundedValue(financing, -10**16, 10**16),
        "free_cash_flow": _boundedValue(freeCashFlow, -10**16, 10**16),
    }


def refreshDailyQuotes(tradingDate):
    try:
        dateObj = datetime.strptime(tradingDate, "%Y-%m-%d")
    except ValueError:
        logger.warning("交易日格式錯誤，無法刷新行情：%s", tradingDate)
        return 0
    if dateObj.weekday() >= 5:
        logger.warning("非交易日，略過刷新行情：%s", tradingDate)
        return 0

    dateStrTWSE = dateObj.strftime("%Y%m%d")
    rocDate = f"{dateObj.year - 1911}/{dateObj.month:02d}/{dateObj.day:02d}"
    records = fetchTWSEDailyQuotes(dateStrTWSE) + fetchTPExDailyQuotes(rocDate)
    if not records:
        logger.warning("交易日 %s 無法刷新行情資料", tradingDate)
        return 0

    conn = getConnection()
    try:
        updated = 0
        for record in records:
            cursor = conn.execute(
                """UPDATE stock_daily_features
                   SET close_price = ?, volume = ?
                   WHERE trading_date = ? AND symbol = ?""",
                (
                    record["close_price"],
                    record["volume"],
                    tradingDate,
                    record["symbol"],
                ),
            )
            updated += cursor.rowcount
        conn.commit()
        logger.info("已刷新 %d 檔每日行情", updated)
        return updated
    finally:
        conn.close()


def updateTechnicalIndicators(tradingDate):
    return updateTechnicalIndicatorsForSymbols(tradingDate=tradingDate)


def updateTechnicalIndicatorsForSymbols(tradingDate=None, symbols=None):
    conn = getConnection()
    try:
        params = []
        filters = []
        if tradingDate:
            filters.append("trading_date = ?")
            params.append(tradingDate)
        if symbols:
            placeholders = ",".join("?" for _ in symbols)
            filters.append(f"symbol IN ({placeholders})")
            params.extend(symbols)
        whereSql = f"WHERE {' AND '.join(filters)}" if filters else ""
        targetRows = conn.execute(
            f"SELECT DISTINCT trading_date, symbol FROM stock_daily_features {whereSql}",
            tuple(params),
        ).fetchall()

        updated = 0
        for row in targetRows:
            symbol = row["symbol"]
            targetDate = row["trading_date"]
            history = conn.execute(
                """SELECT close_price FROM stock_daily_features
                   WHERE symbol = ? AND trading_date <= ?
                   ORDER BY trading_date ASC""",
                (symbol, targetDate),
            ).fetchall()
            prices = [item["close_price"] for item in history if item["close_price"]]
            if len(prices) < 5:
                continue

            conn.execute(
                """UPDATE stock_daily_features
                   SET ma5 = ?, ma20 = ?, ma60 = ?, rsi = ?, macd = ?
                   WHERE trading_date = ? AND symbol = ?""",
                (
                    calculateMA(prices, 5),
                    calculateMA(prices, 20),
                    calculateMA(prices, 60),
                    calculateRSI(prices),
                    calculateMACD(prices),
                    targetDate,
                    symbol,
                ),
            )
            updated += 1

        conn.commit()
        logger.info("已更新 %d 檔技術指標", updated)
    finally:
        conn.close()


def runTechnicalCoverageBatch(tradingDate=None, limit=None):
    tradingDate = tradingDate or getLatestMarketFeatureDate()
    limit = int(limit or TECHNICAL_COVERAGE_BATCH_SIZE)
    if not tradingDate or limit <= 0:
        return {"trading_date": tradingDate, "processed": 0, "updated": 0, "missing": 0}

    candidates = _technicalCoverageCandidates(tradingDate, limit)
    processed = 0
    updated = 0
    missing = 0
    for symbol in candidates:
        processed += 1
        try:
            records = fetchHistoricalDailyRows(symbol)
            if not records:
                missing += 1
                continue
            inserted = saveBackfilledDailyPrices(symbol, records)
            updateTechnicalIndicatorsForSymbols(tradingDate=tradingDate, symbols=[symbol])
            updated += 1 if inserted or _hasTechnicalForDate(symbol, tradingDate) else 0
        except Exception:
            logger.exception("技術覆蓋補強失敗：%s", symbol)
            missing += 1
        if TECHNICAL_COVERAGE_SLEEP_SECONDS:
            time.sleep(TECHNICAL_COVERAGE_SLEEP_SECONDS)
    result = {"trading_date": tradingDate, "processed": processed, "updated": updated, "missing": missing}
    logger.info("技術覆蓋補強完成：%s", result)
    return result


def runCashflowCoverageBatch(tradingDate=None, limit=None):
    tradingDate = tradingDate or getLatestMarketFeatureDate()
    limit = int(limit or CASHFLOW_COVERAGE_BATCH_SIZE)
    if not tradingDate or limit <= 0 or not FINMIND_CASHFLOW_ENABLED:
        return {"trading_date": tradingDate, "processed": 0, "updated": 0, "missing": 0, "rate_limited": False}

    candidates = _cashflowCoverageCandidates(tradingDate, limit)
    processed = 0
    updated = 0
    missing = 0
    rateLimited = False
    for symbol in candidates:
        processed += 1
        result = enrichCashFlowForSymbol(symbol)
        if result and result.get("rate_limited"):
            rateLimited = True
            missing += 1
            break
        if result and not result.get("missing_data") and result.get("cash_flow_date"):
            updated += 1
        else:
            missing += 1
        if CASHFLOW_COVERAGE_SLEEP_SECONDS:
            time.sleep(CASHFLOW_COVERAGE_SLEEP_SECONDS)
    result = {
        "trading_date": tradingDate,
        "processed": processed,
        "updated": updated,
        "missing": missing,
        "rate_limited": rateLimited,
    }
    logger.info("現金流覆蓋補強完成：%s", result)
    return result


def _technicalCoverageCandidates(tradingDate, limit):
    conn = getConnection()
    try:
        rows = conn.execute(
            """SELECT symbol
               FROM stock_daily_features
               WHERE trading_date = ?
                 AND length(symbol) = 4
                 AND substr(symbol, 1, 1) != '0'
                 AND close_price IS NOT NULL
                 AND (ma20 IS NULL OR ma60 IS NULL OR rsi IS NULL)
               ORDER BY volume DESC
               LIMIT ?""",
            (tradingDate, limit),
        ).fetchall()
        return [row["symbol"] for row in rows]
    finally:
        conn.close()


def _cashflowCoverageCandidates(tradingDate, limit):
    conn = getConnection()
    try:
        rows = conn.execute(
            """SELECT symbol
               FROM stock_daily_features
               WHERE trading_date = ?
                 AND length(symbol) = 4
                 AND substr(symbol, 1, 1) != '0'
                 AND close_price IS NOT NULL
                 AND (cash_flow_date IS NULL OR operating_cash_flow IS NULL)
               ORDER BY volume DESC
               LIMIT ?""",
            (tradingDate, limit),
        ).fetchall()
        return [row["symbol"] for row in rows]
    finally:
        conn.close()


def _hasTechnicalForDate(symbol, tradingDate):
    conn = getConnection()
    try:
        row = conn.execute(
            """SELECT ma20, ma60, rsi
               FROM stock_daily_features
               WHERE symbol = ? AND trading_date = ?""",
            (symbol, tradingDate),
        ).fetchone()
        return bool(row and row["ma20"] is not None and row["ma60"] is not None and row["rsi"] is not None)
    finally:
        conn.close()


def fetchHistoricalDailyRows(symbol, targetDays=260):
    symbol = resolveStockSymbol(symbol)
    if not symbol:
        return []

    startDate = datetime.now() - timedelta(days=int(targetDays * 1.8) + 30)
    rows = _retryCall(
        f"twstock historical {symbol}",
        lambda: twstock.Stock(symbol).fetch_from(startDate.year, startDate.month),
    )
    records = []
    for row in rows[-targetDays:]:
        if not getattr(row, "date", None) or not getattr(row, "close", None):
            continue
        records.append({
            "trading_date": row.date.strftime("%Y-%m-%d"),
            "symbol": symbol,
            "close_price": float(row.close),
            "volume": int(getattr(row, "capacity", 0) or 0),
        })
    return records


def saveBackfilledDailyPrices(symbol, records):
    symbol = resolveStockSymbol(symbol)
    if not symbol or not records:
        return 0

    conn = getConnection()
    try:
        inserted = 0
        affectedDates = []
        for record in records:
            cursor = conn.execute(
                """INSERT OR IGNORE INTO stock_daily_features
                   (trading_date, symbol, close_price, volume)
                   VALUES (?, ?, ?, ?)""",
                (
                    record["trading_date"],
                    symbol,
                    record["close_price"],
                    record.get("volume") or 0,
                ),
            )
            if cursor.rowcount:
                inserted += 1
                affectedDates.append(record["trading_date"])
        conn.commit()
    finally:
        conn.close()

    if affectedDates:
        updateTechnicalIndicatorsForSymbols(symbols=[symbol])
    return inserted


def getVolumePercentile(volume, allVolumes):
    if not allVolumes:
        return 0
    return bisect_right(allVolumes, volume) / len(allVolumes)


def projectIntradayVolume(volume, now=None):
    if not volume:
        return 0
    now = now or datetime.now()
    sessionStart = now.replace(hour=9, minute=0, second=0, microsecond=0)
    sessionEnd = now.replace(hour=13, minute=30, second=0, microsecond=0)
    if now <= sessionStart:
        return volume
    elapsed = min(max((now - sessionStart).total_seconds(), 60), (sessionEnd - sessionStart).total_seconds())
    session = (sessionEnd - sessionStart).total_seconds()
    factor = session / elapsed
    return int(volume * factor)


def _ema(prices, period):
    multiplier = 2 / (period + 1)
    ema = sum(prices[:period]) / period
    for price in prices[period:]:
        ema = (price - ema) * multiplier + ema
    return ema


def _getPreviousClose(symbol):
    conn = getConnection()
    try:
        row = conn.execute(
            """SELECT close_price FROM stock_daily_features
               WHERE symbol = ? ORDER BY trading_date DESC LIMIT 1""",
            (symbol,),
        ).fetchone()
        return row["close_price"] if row else None
    finally:
        conn.close()


def _toFloat(value):
    text = str(value or "").replace(",", "").strip()
    if not text or text == "-":
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _toInt(value):
    text = str(value or "").replace(",", "").strip()
    if not text or text == "-":
        return None
    try:
        return int(float(text))
    except ValueError:
        return None


def _ratioPct(numerator, denominator):
    if numerator is None or denominator in (None, 0):
        return None
    return round(numerator / denominator * 100, 2)


def _boundedPct(value, lower, upper):
    if value is None:
        return None
    if value < lower or value > upper:
        return None
    return round(value, 2)


def _boundedValue(value, lower, upper):
    if value is None:
        return None
    if value < lower or value > upper:
        return None
    return value


def _isWeekdayDate(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").weekday() < 5
    except (TypeError, ValueError):
        return False


def _trimRealtimeCache(now=None, maxItems=1024, ttlSeconds=120):
    if not _REALTIME_CACHE:
        return
    now = now or time.time()
    staleKeys = [key for key, value in _REALTIME_CACHE.items() if now - value["ts"] > ttlSeconds]
    for key in staleKeys:
        _REALTIME_CACHE.pop(key, None)
    if len(_REALTIME_CACHE) <= maxItems:
        return
    oldest = sorted(_REALTIME_CACHE.items(), key=lambda item: item[1]["ts"])
    for key, _value in oldest[: len(_REALTIME_CACHE) - maxItems]:
        _REALTIME_CACHE.pop(key, None)


def _parseRealtimePayload(symbol, payload):
    if not payload or not payload.get("success"):
        return None

    info = payload.get("info", {})
    realtime = payload.get("realtime", {})
    previousClose = _getPreviousClose(symbol)
    bid = _toFloat((realtime.get("best_bid_price") or [None])[0])
    ask = _toFloat((realtime.get("best_ask_price") or [None])[0])
    midpoint = round((bid + ask) / 2, 2) if bid is not None and ask is not None else None
    price = (
        _toFloat(realtime.get("latest_trade_price"))
        or midpoint
        or _toFloat(realtime.get("open"))
        or previousClose
    )
    change = None
    changePct = None
    if price is not None and previousClose not in (None, 0):
        change = round(price - previousClose, 2)
        changePct = round(change / previousClose * 100, 2)

    return {
        "symbol": symbol,
        "name": info.get("name") or getStockName(symbol),
        "price": price,
        "change": change,
        "change_pct": changePct,
        "open": _toFloat(realtime.get("open")),
        "high": _toFloat(realtime.get("high")),
        "low": _toFloat(realtime.get("low")),
        "volume": (_toInt(realtime.get("accumulate_trade_volume")) or _toInt(realtime.get("trade_volume")) or 0) * 1000,
        "time": info.get("time"),
    }


def _hasCurrentRealtimeQuote(now):
    dateKey = now.strftime("%Y-%m-%d")
    currentTs = time.time()
    if (
        _MARKET_OPEN_CACHE["date"] == dateKey
        and currentTs - _MARKET_OPEN_CACHE["ts"] <= 60
    ):
        return _MARKET_OPEN_CACHE["open"]

    isOpen = False
    try:
        payload = _getRealtimePayload("2330", source="twstock market open probe")
        quotePayload = payload.get("2330") if isinstance(payload.get("2330"), dict) else payload
        if quotePayload.get("success"):
            info = quotePayload.get("info", {})
            realtime = quotePayload.get("realtime", {})
            quoteTime = str(info.get("time") or "")
            hasTodayTime = quoteTime.startswith(dateKey)
            hasTrade = any(
                value is not None
                for value in (
                    _toFloat(realtime.get("latest_trade_price")),
                    _toFloat((realtime.get("best_bid_price") or [None])[0]),
                    _toFloat((realtime.get("best_ask_price") or [None])[0]),
                    _toFloat(realtime.get("open")),
                )
            )
            isOpen = hasTodayTime and hasTrade
    except Exception:
        logger.exception("驗證市場即時開盤狀態失敗")

    _MARKET_OPEN_CACHE.update({"ts": currentTs, "date": dateKey, "open": isOpen})
    return isOpen


def _getJson(url, source, expectedType=None, follow_redirects=False):
    def operation():
        response = _httpClient.get(url, follow_redirects=follow_redirects)
        response.raise_for_status()
        try:
            data = response.json()
        except ValueError as exc:
            raise DataSourceError(f"{source} returned invalid JSON") from exc

        if expectedType and not isinstance(data, expectedType):
            _warnUnexpectedShape(
                source,
                f"expected {expectedType.__name__}, got {type(data).__name__}",
            )
            raise DataSourceError(f"{source} returned unexpected JSON shape")
        return data

    return _retryCall(source, operation)


def _getText(url, source, follow_redirects=True):
    def operation():
        response = _httpClient.get(
            url,
            follow_redirects=follow_redirects,
            headers={"Referer": f"{MOPS_OV_BASE}/mops/web/t05st01"},
        )
        response.raise_for_status()
        return response.text

    return _retryCall(source, operation)


def _getRealtimePayload(target, source):
    def operation():
        payload = twstock.realtime.get(target)
        if not isinstance(payload, dict):
            _warnUnexpectedShape(source, f"expected dict, got {type(payload).__name__}")
            raise DataSourceError(f"{source} returned unexpected payload")
        if not payload.get("success"):
            _warnUnexpectedShape(source, f"success=false payload_keys={list(payload.keys())[:5]}")
            raise DataSourceError(f"{source} returned success=false")
        return payload

    return _retryCall(source, operation)


def _retryCall(source, operation):
    lastError = None
    for attempt in range(1, _HTTP_RETRY_ATTEMPTS + 1):
        try:
            result = operation()
            if isinstance(result, httpx.Response):
                result.raise_for_status()
            if attempt > 1:
                logger.info("外部資料來源重試成功 source=%s attempt=%d", source, attempt)
            return result
        except httpx.HTTPStatusError as exc:
            lastError = exc
            statusCode = exc.response.status_code
            shouldRetry = statusCode == 429 or statusCode >= 500
            logger.warning(
                "外部資料來源 HTTP 失敗 source=%s attempt=%d/%d status=%s retry=%s",
                source,
                attempt,
                _HTTP_RETRY_ATTEMPTS,
                statusCode,
                shouldRetry,
            )
            if not shouldRetry:
                raise
        except (httpx.TimeoutException, httpx.TransportError, DataSourceError) as exc:
            lastError = exc
            logger.warning(
                "外部資料來源暫時失敗 source=%s attempt=%d/%d error=%s",
                source,
                attempt,
                _HTTP_RETRY_ATTEMPTS,
                exc.__class__.__name__,
            )
        except Exception as exc:
            lastError = exc
            logger.warning(
                "外部資料來源呼叫例外 source=%s attempt=%d/%d error=%s",
                source,
                attempt,
                _HTTP_RETRY_ATTEMPTS,
                exc.__class__.__name__,
            )

        if attempt < _HTTP_RETRY_ATTEMPTS:
            time.sleep(_HTTP_RETRY_BACKOFF_SECONDS * attempt)

    raise DataSourceError(f"{source} failed after {_HTTP_RETRY_ATTEMPTS} attempts") from lastError


def _warnUnexpectedShape(source, detail):
    logger.warning("外部資料格式異常 source=%s detail=%s", source, detail)
