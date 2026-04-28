import json
import logging
from datetime import date, datetime
from hashlib import md5

from app.database import getConnection, getLatestMarketFeatureDate
from app.services.stock_service import (
    getRealtimeQuotes,
    getStockGroup,
    getVolumePercentile,
    projectIntradayVolume,
)

logger = logging.getLogger(__name__)


# 執行每日推薦評分並寫入快照
def runDailyScoring(tradingDate=None):
    if not tradingDate:
        tradingDate = date.today().isoformat()

    conn = getConnection()
    try:
        features = conn.execute(
            "SELECT * FROM stock_daily_features WHERE trading_date = ?",
            (tradingDate,),
        ).fetchall()
    finally:
        conn.close()

    if not features:
        logger.warning("無可用資料進行評分：%s", tradingDate)
        return
    if len(features) < 100:
        logger.warning("交易日 %s 市場樣本不足（%d），跳過評分", tradingDate, len(features))
        return

    volumeRanks = sorted(row["volume"] for row in features if row["volume"] is not None)
    swingResults = []
    longResults = []

    for row in features:
        f = dict(row)
        if _shouldExclude(f):
            continue

        swingAnalysis = _scoreSwing(f, volumeRanks)
        swingScore = swingAnalysis["score_total"]
        if swingScore > 50:
            swingResults.append({
                "symbol": f["symbol"],
                "score": swingScore,
                "score_technical": swingAnalysis["score_technical"],
                "score_fundamental": swingAnalysis["score_fundamental"],
                "score_risk": swingAnalysis["score_risk"],
                "score_momentum": swingAnalysis["score_momentum"],
                "score_quality": swingAnalysis["score_quality"],
                "score_value": swingAnalysis["score_value"],
                "score_growth": swingAnalysis["score_growth"],
                "score_low_risk": swingAnalysis["score_low_risk"],
                "score_liquidity": swingAnalysis["score_liquidity"],
                "data_quality": swingAnalysis["data_quality"],
                "reasons": swingAnalysis["reasons"],
                "risks": swingAnalysis["risks"],
                "industry": getStockGroup(f["symbol"]),
            })

        longAnalysis = _scoreLongTerm(f)
        longScore = longAnalysis["score_total"]
        if longScore >= 50:
            longResults.append({
                "symbol": f["symbol"],
                "score": longScore,
                "score_technical": longAnalysis["score_technical"],
                "score_fundamental": longAnalysis["score_fundamental"],
                "score_risk": longAnalysis["score_risk"],
                "score_momentum": longAnalysis["score_momentum"],
                "score_quality": longAnalysis["score_quality"],
                "score_value": longAnalysis["score_value"],
                "score_growth": longAnalysis["score_growth"],
                "score_low_risk": longAnalysis["score_low_risk"],
                "score_liquidity": longAnalysis["score_liquidity"],
                "data_quality": longAnalysis["data_quality"],
                "reasons": longAnalysis["reasons"],
                "risks": longAnalysis["risks"],
                "industry": getStockGroup(f["symbol"]),
            })

    swingResults.sort(key=_resultSortKey)
    longResults.sort(key=_resultSortKey)

    _saveSnapshots(tradingDate, "swing", _diversifyByIndustry(swingResults)[:10])
    _saveSnapshots(tradingDate, "long_term", _diversifyByIndustry(longResults)[:10])

    logger.info(
        "評分完成：波段 %d 檔、長投 %d 檔",
        min(len(swingResults), 10),
        min(len(longResults), 10),
    )


def computeIntradayRecommendations(strategyType="swing", limit=5, universeLimit=480):
    conn = getConnection()
    try:
        latestDate = getLatestMarketFeatureDate()
        if not latestDate:
            return []

        rows = conn.execute(
            """SELECT * FROM stock_daily_features
               WHERE trading_date = ?
                 AND length(symbol) = 4
                 AND substr(symbol, 1, 1) != '0'
               ORDER BY volume DESC
               LIMIT ?""",
            (latestDate, universeLimit),
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        return []

    baseFeatures = [dict(row) for row in rows if not _shouldExclude(dict(row))]
    realtimeQuotes = getRealtimeQuotes([row["symbol"] for row in baseFeatures])
    if not realtimeQuotes:
        return []

    intradayRows = []
    projectedVolumes = []
    currentTime = datetime.now()
    for feature in baseFeatures:
        quote = realtimeQuotes.get(feature["symbol"])
        if not quote or quote.get("price") is None:
            continue

        intradayFeature = dict(feature)
        projectedVolume = projectIntradayVolume(quote.get("volume") or 0, currentTime)
        intradayFeature["close_price"] = quote["price"]
        intradayFeature["volume"] = projectedVolume or feature.get("volume") or 0
        intradayFeature["realtime_price"] = quote["price"]
        intradayFeature["realtime_change_pct"] = quote.get("change_pct")
        intradayFeature["realtime_time"] = quote.get("time")
        intradayFeature["realtime_volume"] = quote.get("volume") or 0

        if _shouldExclude(intradayFeature):
            continue
        intradayRows.append(intradayFeature)
        projectedVolumes.append(intradayFeature["volume"])

    if not intradayRows:
        return []

    projectedVolumes.sort()
    results = []
    for feature in intradayRows:
        if strategyType == "long_term":
            analysis = _scoreLongTerm(feature)
            threshold = 50
        else:
            analysis = _scoreSwing(feature, projectedVolumes)
            threshold = 50

        score = analysis["score_total"]
        if score < threshold:
            continue

        results.append({
            "symbol": feature["symbol"],
            "score_total": score,
            "score": score,
            "score_technical": analysis["score_technical"],
            "score_fundamental": analysis["score_fundamental"],
            "score_risk": analysis["score_risk"],
            "score_momentum": analysis["score_momentum"],
            "score_quality": analysis["score_quality"],
            "score_value": analysis["score_value"],
            "score_growth": analysis["score_growth"],
            "score_low_risk": analysis["score_low_risk"],
            "score_liquidity": analysis["score_liquidity"],
            "data_quality": analysis["data_quality"],
            "reasons_json": json.dumps(analysis["reasons"], ensure_ascii=False),
            "risk_flags_json": json.dumps(analysis["risks"], ensure_ascii=False),
            "strategy_type": strategyType,
            "industry": getStockGroup(feature["symbol"]),
            "realtime_price": feature.get("realtime_price"),
            "realtime_change_pct": feature.get("realtime_change_pct"),
            "realtime_time": feature.get("realtime_time"),
        })

    results.sort(key=_resultSortKey)
    return _diversifyByIndustry(results)[:limit]


def scoreFeature(feature, strategyType="swing", volumeRanks=None):
    f = dict(feature or {})
    if strategyType == "long_term":
        return _scoreLongTerm(f)
    return _scoreSwing(f, volumeRanks or [f.get("volume") or 0])


# 前置排除條件
def _shouldExclude(f):
    symbol = f.get("symbol", "")
    # 排除 ETF、權證等非一般股票（代碼 4 位且以 1~9 開頭為個股）
    if not symbol or len(symbol) != 4 or not symbol[0].isdigit() or symbol[0] == "0":
        return True
    events = _loads(f.get("event_flags_json"), [])
    if any(e in events for e in ["attention", "disposition", "halt"]):
        return True
    if (f.get("volume") or 0) < 500000:
        return True
    if not f.get("close_price") or f["close_price"] <= 0:
        return True
    return False


# 波段評分邏輯：技術趨勢為主，搭配量價與基本面催化，最後再扣風險
def _scoreSwing(f, volumeRanks):
    reasons = []
    risks = []
    cp = f.get("close_price") or 0
    ma5 = f.get("ma5")
    ma20 = f.get("ma20")
    ma60 = f.get("ma60")
    rsi = f.get("rsi")
    macd = f.get("macd")
    volume = f.get("volume") or 0
    revenueYoy = f.get("revenue_yoy")
    eps = f.get("eps")
    netMargin = f.get("net_margin")

    dataQuality = _dataQualityScore(f, "swing")
    dataPenalty = _dataQualityPenalty(dataQuality)

    technicalScore = 0
    if ma5 and cp > ma5:
        technicalScore += 8
        reasons.append(f"短線：現價 {cp:.2f} 高於 MA5 {ma5:.2f}")
    if ma20 and cp > ma20:
        technicalScore += 10
        reasons.append(f"趨勢：站上 MA20 {ma20:.2f}")
    elif not ma20 and ma5 and cp > ma5:
        technicalScore += 6
        reasons.append("短線：站上 MA5，但中期資料仍待補齊")
    if ma60 and cp > ma60:
        technicalScore += 8
        reasons.append(f"中期：站上 MA60 {ma60:.2f}")
    if ma5 and ma20 and ma5 > ma20:
        technicalScore += 6
        reasons.append("短中期均線多頭排列")
    if ma20 and ma60 and ma20 > ma60:
        technicalScore += 4
    if macd and macd > 0:
        technicalScore += 6
        reasons.append(f"動能：MACD {macd:.2f} 站上零軸")
    if rsi and 55 <= rsi <= 72:
        technicalScore += 8
        reasons.append(f"動能：RSI {rsi:.1f} 偏強但未過熱")
    elif not rsi and ma5 and cp > ma5:
        technicalScore += 4
    technicalScore = min(technicalScore, 45)

    volumeScore = 0
    volumePct = getVolumePercentile(volume, volumeRanks)
    if volume >= 5_000_000:
        volumeScore += 5
    if volume >= 20_000_000:
        volumeScore += 6
        reasons.append(f"量價：成交量 {volume / 100_000_000:.1f} 億股，流動性足")
    if volume >= 50_000_000 or volumePct >= 0.7:
        volumeScore += 8
        reasons.append(f"量價：量能位階約前 {(1 - volumePct) * 100:.0f}%")
    if volumePct >= 0.9:
        volumeScore += 6
    volumeScore = min(volumeScore, 20)

    fundamentalScore = 0
    if revenueYoy and revenueYoy > 10:
        fundamentalScore += 7
        reasons.append(f"營收年增 {revenueYoy:.1f}%")
    if revenueYoy and revenueYoy > 20:
        fundamentalScore += 3
    if eps and eps > 0:
        fundamentalScore += 4
    if netMargin and netMargin > 5:
        fundamentalScore += 4
    fundamentalScore = min(fundamentalScore, 15)

    riskPenalty = 0
    if rsi and rsi > 82:
        riskPenalty += 6
        risks.append("RSI 過熱")
    if rsi and rsi < 30:
        riskPenalty += 6
        risks.append("RSI 過低")
    if ma20 and cp > ma20 * 1.15:
        riskPenalty += 5
        risks.append("股價乖離月線過大")
    if revenueYoy and revenueYoy < -10:
        riskPenalty += 4
        risks.append("營收動能轉弱")
    if eps is not None and eps <= 0:
        riskPenalty += 4
        risks.append("獲利支撐偏弱")
    riskPenalty = min(riskPenalty, 20)

    lowRiskScore = max(20 - riskPenalty, 0)
    scoreTotal = technicalScore + volumeScore + fundamentalScore - riskPenalty - dataPenalty

    if not risks:
        risks.append("留意整體市場風險")
    if dataQuality < 70:
        risks.append(f"資料完整度 {dataQuality:.0f}%，評分信心較低")
    if not reasons:
        reasons.append("符合基本篩選條件")

    return {
        "score_total": max(scoreTotal, 0),
        "score_technical": technicalScore + volumeScore,
        "score_fundamental": fundamentalScore,
        "score_risk": -riskPenalty,
        "score_momentum": technicalScore,
        "score_quality": min(fundamentalScore, 10),
        "score_value": 0,
        "score_growth": max(fundamentalScore - 8, 0),
        "score_low_risk": lowRiskScore,
        "score_liquidity": volumeScore,
        "data_quality": dataQuality,
        "reasons": _selectSwingReasons(reasons),
        "risks": risks[:2],
    }


# 長投評分邏輯：品質與成長優先，再看估值與下檔風險
def _scoreLongTerm(f):
    reasons = []
    risks = []
    pe = f.get("pe")
    pb = f.get("pb")
    dy = f.get("dividend_yield")
    revenueYoy = f.get("revenue_yoy")
    eps = f.get("eps")
    grossMargin = f.get("gross_margin")
    operatingMargin = f.get("operating_margin")
    netMargin = f.get("net_margin")
    debtRatio = f.get("debt_ratio")
    currentRatio = f.get("current_ratio")
    roe = f.get("roe")
    roa = f.get("roa")
    operatingCashFlow = f.get("operating_cash_flow")
    freeCashFlow = f.get("free_cash_flow")
    ma60 = f.get("ma60")
    cp = f.get("close_price") or 0
    events = _loads(f.get("event_flags_json"), [])

    if any(e in events for e in ["attention", "disposition", "halt"]):
        return {
            "score_total": 0,
            "score_technical": 0,
            "score_fundamental": 0,
            "score_risk": -20,
            "score_momentum": 0,
            "score_quality": 0,
            "score_value": 0,
            "score_growth": 0,
            "score_low_risk": 0,
            "score_liquidity": 0,
            "data_quality": _dataQualityScore(f, "long_term"),
            "reasons": ["列入風險事件名單"],
            "risks": ["注意/處置/暫停交易"],
        }

    qualityScore = 0
    if pe and pe > 0:
        qualityScore += 6
        reasons.append("獲利條件：本益比為正，市場仍給予獲利評價")
    if eps and eps > 0:
        qualityScore += 9
        reasons.append(f"EPS {eps:.2f}")
    if roe and roe > 8:
        qualityScore += 8
        reasons.append(f"ROE {roe:.1f}%")
    if roa and roa > 3:
        qualityScore += 4
    if netMargin and netMargin > 8:
        qualityScore += 9
        reasons.append(f"淨利率 {netMargin:.1f}%")
    elif netMargin and netMargin > 5:
        qualityScore += 7
        reasons.append(f"淨利率 {netMargin:.1f}%")
    if grossMargin and grossMargin > 20:
        qualityScore += 4
    if operatingMargin and operatingMargin > 10:
        qualityScore += 6
    elif operatingMargin and operatingMargin > 5:
        qualityScore += 5
    if operatingCashFlow and operatingCashFlow > 0:
        qualityScore += 6
        reasons.append("營業現金流為正")
    if freeCashFlow and freeCashFlow > 0:
        qualityScore += 4
    qualityScore = min(qualityScore, 30)

    growthScore = 0
    if revenueYoy and revenueYoy > 5:
        growthScore += 12
        reasons.append(f"營收成長 {revenueYoy:.1f}%")
    if revenueYoy and revenueYoy > 15:
        growthScore += 8
    if revenueYoy and revenueYoy > 25:
        growthScore += 5
    if eps and eps < 0:
        growthScore -= 8
    growthScore = max(min(growthScore, 25), -8)

    valuationScore = 0
    if pe and 8 <= pe <= 22:
        valuationScore += 12
        reasons.append("本益比落在合理帶")
    elif pe and 5 < pe < 30:
        valuationScore += 8
    elif pe and 0 < pe <= 5:
        valuationScore += 5
        risks.append("本益比極低，留意景氣循環或一次性獲利")
    if pb and 0 < pb < 2:
        valuationScore += 8
        reasons.append("淨值比不高")
    elif pb and pb < 3:
        valuationScore += 4
    if dy and dy > 2:
        valuationScore += 5
        reasons.append(f"殖利率 {dy:.1f}%")
    if dy and dy > 4:
        valuationScore += 3
    valuationScore = min(valuationScore, 20)

    technicalScore = 0
    if ma60 and cp >= ma60:
        technicalScore += 6
        reasons.append("股價未跌破長期均線")
    elif ma60 and cp < ma60 * 0.9:
        risks.append("股價明顯弱於長期均線")
    if f.get("ma20") and ma60 and f["ma20"] >= ma60:
        technicalScore += 4
    technicalScore = min(technicalScore, 10)

    riskPenalty = 0
    if pe and pe > 40:
        riskPenalty += 8
        risks.append("本益比偏高")
    if pb and pb > 3.5:
        riskPenalty += 6
        risks.append("淨值比偏高")
    if debtRatio and debtRatio > 70:
        riskPenalty += 6
        risks.append("負債比偏高")
    if currentRatio and currentRatio < 120:
        riskPenalty += 4
        risks.append("流動比偏低")
    if operatingCashFlow is not None and operatingCashFlow <= 0:
        riskPenalty += 6
        risks.append("營業現金流偏弱")
    if freeCashFlow is not None and freeCashFlow <= 0:
        riskPenalty += 4
        risks.append("自由現金流偏弱")
    if revenueYoy and revenueYoy < -10:
        riskPenalty += 8
        risks.append("營收衰退")
    if eps and eps < 0:
        riskPenalty += 12
        risks.append("EPS 為負")
    if netMargin and netMargin < 0:
        riskPenalty += 8
        risks.append("淨利率為負")
    missingCoreData = sum(
        1 for value in (pe, pb, revenueYoy, eps, operatingMargin, netMargin) if value is None
    )
    if missingCoreData >= 3:
        riskPenalty += 6
        risks.append("基本面欄位缺漏較多")

    fineTuneScore = _scoreLongTermFineTune(f)
    if fineTuneScore:
        reasons.append("品質細分加權")

    dataQuality = _dataQualityScore(f, "long_term")
    dataPenalty = _dataQualityPenalty(dataQuality)
    lowRiskScore = max(20 - riskPenalty, 0)
    scoreTotal = qualityScore + growthScore + valuationScore + technicalScore + fineTuneScore - riskPenalty - dataPenalty

    if not risks:
        risks.append("短線未必立即發動")
    if dataQuality < 70:
        risks.append(f"資料完整度 {dataQuality:.0f}%，評分信心較低")
    if not reasons:
        reasons.append("符合基本篩選條件")

    return {
        "score_total": max(scoreTotal, 0),
        "score_technical": technicalScore,
        "score_fundamental": qualityScore + growthScore + valuationScore + fineTuneScore,
        "score_risk": -riskPenalty,
        "score_momentum": technicalScore,
        "score_quality": qualityScore + fineTuneScore,
        "score_value": valuationScore,
        "score_growth": growthScore,
        "score_low_risk": lowRiskScore,
        "score_liquidity": _liquidityScore(f),
        "data_quality": dataQuality,
        "reasons": reasons[:3],
        "risks": risks[:2],
    }


def _scoreLongTermFineTune(f):
    bonus = 0
    roe = f.get("roe")
    netMargin = f.get("net_margin")
    revenueYoy = f.get("revenue_yoy")
    dy = f.get("dividend_yield")
    pe = f.get("pe")
    pb = f.get("pb")

    if roe is not None and roe > 8:
        bonus += min((roe - 8) / 12, 1.5)
    if netMargin is not None and netMargin > 8:
        bonus += min((netMargin - 8) / 12, 1.2)
    if revenueYoy is not None and revenueYoy > 5:
        bonus += min((revenueYoy - 5) / 20, 1.2)
    if dy is not None and dy > 2:
        bonus += min((dy - 2) / 6, 0.5)
    if pe is not None and 8 <= pe <= 22:
        bonus += 0.4
    if pb is not None and 0 < pb < 2:
        bonus += 0.2
    if (f.get("operating_cash_flow") or 0) > 0 and (f.get("free_cash_flow") or 0) > 0:
        bonus += 0.5

    return round(min(bonus, 5), 2)


def _selectSwingReasons(reasons):
    selected = []
    preferredTokens = ("趨勢", "量價", "動能", "營收", "短中期", "中期", "短線")
    for token in preferredTokens:
        for reason in reasons:
            if token in reason and reason not in selected:
                selected.append(reason)
                break
        if len(selected) >= 3:
            break
    for reason in reasons:
        if reason not in selected:
            selected.append(reason)
        if len(selected) >= 3:
            break
    return selected[:3]


def _dataQualityScore(f, strategyType):
    if strategyType == "swing":
        fields = ("close_price", "volume", "ma5", "ma20", "ma60", "rsi", "macd")
    else:
        fields = (
            "close_price",
            "volume",
            "ma60",
            "pe",
            "pb",
            "revenue_yoy",
            "eps",
            "operating_margin",
            "net_margin",
            "roe",
            "debt_ratio",
            "current_ratio",
            "operating_cash_flow",
            "free_cash_flow",
        )
    present = sum(1 for field in fields if f.get(field) is not None)
    return round(present / len(fields) * 100, 1)


def _dataQualityPenalty(dataQuality):
    if dataQuality >= 85:
        return 0
    if dataQuality >= 70:
        return 2
    if dataQuality >= 50:
        return 5
    return 8


def _liquidityScore(f):
    volume = f.get("volume") or 0
    if volume >= 50_000_000:
        return 20
    if volume >= 20_000_000:
        return 14
    if volume >= 5_000_000:
        return 8
    if volume >= 500_000:
        return 4
    return 0


# 寫入推薦快照
def _saveSnapshots(tradingDate, strategyType, results):
    conn = getConnection()
    try:
        conn.execute(
            "DELETE FROM recommendation_snapshots WHERE trading_date = ? AND strategy_type = ?",
            (tradingDate, strategyType),
        )
        for r in results:
            conn.execute(
                """INSERT INTO recommendation_snapshots
                   (trading_date, strategy_type, symbol, score_total,
                    score_technical, score_fundamental, score_risk,
                    score_momentum, score_quality, score_value, score_growth,
                    score_low_risk, score_liquidity, data_quality,
                    reasons_json, risk_flags_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    tradingDate,
                    strategyType,
                    r["symbol"],
                    r["score"],
                    r.get("score_technical", 0),
                    r.get("score_fundamental", 0),
                    r.get("score_risk", 0),
                    r.get("score_momentum", 0),
                    r.get("score_quality", 0),
                    r.get("score_value", 0),
                    r.get("score_growth", 0),
                    r.get("score_low_risk", 0),
                    r.get("score_liquidity", 0),
                    r.get("data_quality", 0),
                    json.dumps(r["reasons"], ensure_ascii=False),
                    json.dumps(r["risks"], ensure_ascii=False),
                ),
            )
        conn.commit()
    finally:
        conn.close()


def _diversifyByIndustry(results, maxPerIndustry=2):
    selected = []
    overflow = []
    counts = {}

    for item in results:
        industry = item.get("industry") or "其他"
        if counts.get(industry, 0) < maxPerIndustry:
            selected.append(item)
            counts[industry] = counts.get(industry, 0) + 1
        else:
            overflow.append(item)

    selected.extend(overflow)
    return selected


def _resultSortKey(item):
    return (-item["score"], md5(item["symbol"].encode("utf-8")).hexdigest())


def _loads(value, fallback):
    try:
        return json.loads(value or json.dumps(fallback))
    except Exception:
        return fallback
