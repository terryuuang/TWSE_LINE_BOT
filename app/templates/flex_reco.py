import json

# 品牌色彩
_PRIMARY = "#2B5CE6"
_GREEN = "#16A34A"
_AMBER = "#D97706"
_GRAY = "#6B7280"
_DARK = "#111827"
_LIGHT_BG = "#F9FAFB"


# 建立推薦卡片 carousel（最多 5 張推薦 bubble，可附基準說明）
def buildRecoCarousel(recoList, strategyType="swing", baselineInfo=None):
    bubbles = [_buildRecoBubble(r, strategyType) for r in recoList[:5]]
    notice = _baselineNoticeBubble(baselineInfo)
    if notice:
        bubbles.insert(0, notice)
    return {"type": "carousel", "contents": bubbles}


# 單張推薦 bubble
def _buildRecoBubble(reco, strategyType):
    symbol = reco.get("symbol", "----")
    stockName = reco.get("stock_name", "")
    score = reco.get("score_total", 0)
    realtimePrice = reco.get("realtime_price")
    realtimeChangePct = reco.get("realtime_change_pct")
    realtimeTime = reco.get("realtime_time")
    reasons = json.loads(reco.get("reasons_json", "[]"))
    risks = json.loads(reco.get("risk_flags_json", "[]"))
    eventFlags = _loads(reco.get("event_flags_json"), [])
    eventNotes = _loads(reco.get("event_notes_json"), [])
    typeLabel = "波段" if strategyType == "swing" else ("長期" if strategyType == "long_term" else "綜合")
    isLongTerm = strategyType == "long_term" or reco.get("strategy_type") == "long_term"
    industry = reco.get("industry") or "未分類"

    scoreColor = _GREEN if score >= 75 else (_AMBER if score >= 60 else _GRAY)
    scoreText = _fmtScore(score)

    reasonLines = []
    for r in reasons[:3]:
        reasonLines.append({"type": "text", "text": f"  {r}", "size": "sm", "color": "#374151", "wrap": True})

    riskLine = risks[0] if risks else "留意整體市場風險"

    return {
        "type": "bubble",
        "size": "kilo",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": _LIGHT_BG,
            "paddingAll": "16px",
            "paddingBottom": "12px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": symbol, "weight": "bold", "size": "xl", "color": _DARK},
                        {
                            "type": "box",
                            "layout": "vertical",
                            "contents": [
                                {
                                    "type": "text",
                                    "text": typeLabel,
                                    "size": "xs",
                                    "color": _PRIMARY,
                                    "align": "center",
                                },
                            ],
                            "backgroundColor": "#EEF2FF",
                            "cornerRadius": "4px",
                            "paddingAll": "4px",
                            "width": "40px",
                            "alignItems": "center",
                        },
                    ],
                    "justifyContent": "space-between",
                    "alignItems": "center",
                },
                {"type": "text", "text": f"{stockName or ' '}｜{industry}", "size": "sm", "color": _GRAY, "margin": "sm"},
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "lg",
            "paddingAll": "16px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "評分", "size": "sm", "color": _GRAY, "flex": 0},
                        {"type": "text", "text": scoreText, "size": "xxl", "weight": "bold", "color": scoreColor, "align": "end"},
                    ],
                    "alignItems": "center",
                },
                _scoreBreakdownBox(reco),
                _dataFreshnessBox(reco),
                _pricePlanBox(reco, isLongTerm),
                *(
                    [{
                        "type": "box",
                        "layout": "horizontal",
                        "contents": [
                            {"type": "text", "text": "即時", "size": "sm", "color": _GRAY, "flex": 0},
                            {
                                "type": "text",
                                "text": f"{realtimePrice:,.2f}  {realtimeChangePct:+.2f}%",
                                "size": "sm",
                                "weight": "bold",
                                "color": _GREEN if (realtimeChangePct or 0) >= 0 else "#DC2626",
                                "align": "end",
                                "wrap": True,
                            },
                        ],
                        "alignItems": "center",
                    }] if realtimePrice is not None and realtimeChangePct is not None else []
                ),
                *(
                    [{
                        "type": "text",
                        "text": f"更新時間 {realtimeTime[11:16]}",
                        "size": "xs",
                        "color": "#94A3B8",
                    }] if realtimeTime else []
                ),
                *(
                    [_fundamentalBox(reco)] if isLongTerm else []
                ),
                *(
                    [_cashflowNoticeBox(reco)] if isLongTerm and reco.get("cashflow_notice") else []
                ),
                *(
                    [_eventRiskBox(eventFlags, eventNotes)] if eventFlags else []
                ),
                {"type": "separator", "color": "#E5E7EB"},
                _structureBox(reco, isLongTerm),
                {
                    "type": "box",
                    "layout": "vertical",
                    "spacing": "xs",
                    "contents": [
                        {"type": "text", "text": "推薦理由", "size": "xs", "color": _GRAY},
                        *reasonLines,
                    ],
                },
                {
                    "type": "box",
                    "layout": "vertical",
                    "contents": [
                        {"type": "text", "text": f"風險提示：{riskLine}", "size": "xs", "color": "#9CA3AF", "wrap": True},
                    ],
                },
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
                    "action": {"type": "postback", "label": "加入最愛", "data": f"task=watchlist_add&symbol={symbol}"},
                    "style": "primary",
                    "height": "sm",
                    "color": _PRIMARY,
                },
                {
                    "type": "button",
                    "action": {"type": "postback", "label": "詳細分析", "data": f"task=ai_chat&symbol={symbol}"},
                    "style": "link",
                    "height": "sm",
                    "color": _PRIMARY,
                },
            ],
        },
    }


def _fundamentalBox(reco):
    period = reco.get("report_period") or "最新財報"
    return {
        "type": "box",
        "layout": "vertical",
        "backgroundColor": "#F8FAFC",
        "cornerRadius": "10px",
        "paddingAll": "10px",
        "spacing": "xs",
        "contents": [
            {"type": "text", "text": f"基本面｜{period}", "size": "xs", "color": _GRAY},
            _metricRow("EPS", _fmt(reco.get("eps"))),
            _metricRow("PE / PB", f"{_fmt(reco.get('pe'))} / {_fmt(reco.get('pb'))}"),
            _metricRow("ROE / 負債比", f"{_fmt(reco.get('roe'), '%')} / {_fmt(reco.get('debt_ratio'), '%')}"),
            _metricRow("殖利率", _fmt(reco.get("dividend_yield"), "%")),
            _metricRow("營收 YoY", _fmt(reco.get("revenue_yoy"), "%")),
            _metricRow("營益率 / 淨利率", f"{_fmt(reco.get('operating_margin'), '%')} / {_fmt(reco.get('net_margin'), '%')}"),
            _metricRow("營業 / 自由現流", f"{_fmtB(reco.get('operating_cash_flow'))} / {_fmtB(reco.get('free_cash_flow'))}"),
        ],
    }


def _cashflowNoticeBox(reco):
    title = "FinMind 限流中" if reco.get("cashflow_rate_limited") else "現金流補強提醒"
    return {
        "type": "box",
        "layout": "vertical",
        "backgroundColor": "#FFFBEB",
        "cornerRadius": "10px",
        "paddingAll": "10px",
        "spacing": "xs",
        "contents": [
            {"type": "text", "text": title, "size": "xs", "weight": "bold", "color": "#B45309"},
            {"type": "text", "text": reco.get("cashflow_notice") or "現金流資料暫時不足", "size": "xs", "color": "#92400E", "wrap": True},
        ],
    }


def _eventRiskBox(flags, notes):
    labelMap = {
        "attention": "注意股",
        "disposition": "處置股",
        "halt": "暫停交易",
    }
    labels = " / ".join(labelMap.get(flag, flag) for flag in flags)
    note = notes[0] if notes else "交易所公告風險事件，需先確認流動性與交易限制。"
    return {
        "type": "box",
        "layout": "vertical",
        "backgroundColor": "#FEF2F2",
        "cornerRadius": "10px",
        "paddingAll": "10px",
        "spacing": "xs",
        "contents": [
            {"type": "text", "text": labels, "size": "xs", "weight": "bold", "color": "#B91C1C"},
            {"type": "text", "text": note, "size": "xs", "color": "#7F1D1D", "wrap": True},
        ],
    }


def _metricRow(label, value):
    return {
        "type": "box",
        "layout": "horizontal",
        "contents": [
            {"type": "text", "text": label, "size": "xs", "color": _GRAY, "flex": 1},
            {"type": "text", "text": value, "size": "xs", "color": _DARK, "weight": "bold", "align": "end", "flex": 1},
        ],
    }


def _pricePlanBox(reco, isLongTerm):
    plan = _tradePlan(reco, isLongTerm)
    return {
        "type": "box",
        "layout": "vertical",
        "backgroundColor": "#EFF6FF",
        "cornerRadius": "10px",
        "paddingAll": "10px",
        "spacing": "xs",
        "contents": [
            {"type": "text", "text": "價格計畫｜情境估算，非保證預測", "size": "xxs", "color": _PRIMARY, "weight": "bold"},
            _metricRow("現價/基準", plan["price"]),
            _metricRow("情境目標", plan["target"]),
            _metricRow("轉弱/停損", plan["weak"]),
        ],
    }


def _structureBox(reco, isLongTerm):
    return {
        "type": "box",
        "layout": "vertical",
        "spacing": "xs",
        "contents": [
            {"type": "text", "text": "結構判讀", "size": "xs", "color": _GRAY},
            {"type": "text", "text": _structureText(reco, isLongTerm), "size": "xs", "color": "#374151", "wrap": True},
        ],
    }


def _tradePlan(reco, isLongTerm):
    price = _num(reco.get("realtime_price")) or _num(reco.get("close_price"))
    ma20 = _num(reco.get("ma20"))
    ma60 = _num(reco.get("ma60"))
    rsi = _num(reco.get("rsi"))
    if not price:
        return {"price": "—", "target": "—", "weak": "—"}

    if isLongTerm:
        weak = (ma60 * 0.97) if ma60 else price * 0.9
        multiplier = 1.18 if (_num(reco.get("roe")) or 0) >= 15 and (_num(reco.get("net_margin")) or 0) >= 8 else 1.12
        target = price * multiplier
    else:
        anchors = [value for value in (ma20, ma60) if value and value < price]
        weak = (max(anchors) * 0.98) if anchors else price * 0.93
        risk = max(price - weak, price * 0.03)
        target = price + risk * (1.5 if rsi and rsi > 72 else 1.8)
        target = max(target, price * 1.05)

    return {
        "price": _fmt(price),
        "target": _fmt(target),
        "weak": _fmt(weak),
    }


def _structureText(reco, isLongTerm):
    industry = reco.get("industry") or "未分類"
    if isLongTerm:
        parts = [f"產業：{industry}"]
        if reco.get("roe") is not None:
            parts.append(f"ROE {_fmt(reco.get('roe'), '%')}")
        if reco.get("net_margin") is not None:
            parts.append(f"淨利率 {_fmt(reco.get('net_margin'), '%')}")
        if reco.get("pe") is not None or reco.get("pb") is not None:
            parts.append(f"PE/PB {_fmt(reco.get('pe'))}/{_fmt(reco.get('pb'))}")
        if reco.get("revenue_yoy") is not None:
            parts.append(f"營收YoY {_fmt(reco.get('revenue_yoy'), '%')}")
        return "；".join(parts)

    close = _num(reco.get("realtime_price")) or _num(reco.get("close_price"))
    parts = [f"產業：{industry}"]
    if close:
        maState = []
        for label, key in (("MA5", "ma5"), ("MA20", "ma20"), ("MA60", "ma60")):
            value = _num(reco.get(key))
            if value:
                maState.append(f"{label}{'上方' if close >= value else '下方'}")
        if maState:
            parts.append("均線：" + "/".join(maState))
    if reco.get("rsi") is not None:
        parts.append(f"RSI {_fmt(reco.get('rsi'))}")
    if reco.get("macd") is not None:
        parts.append(f"MACD {_fmt(reco.get('macd'))}")
    if reco.get("volume") is not None:
        parts.append(f"量 {_fmtB(reco.get('volume'))}")
    return "；".join(parts)


def _scoreBreakdownBox(reco):
    return {
        "type": "box",
        "layout": "horizontal",
        "backgroundColor": "#F8FAFC",
        "cornerRadius": "8px",
        "paddingAll": "8px",
        "spacing": "sm",
        "contents": [
            _scorePart("技術", reco.get("score_technical")),
            _scorePart("基本", reco.get("score_fundamental")),
            _scorePart("風險", reco.get("score_risk")),
            _scorePart("完整", reco.get("data_quality"), "%"),
        ],
    }


def _scorePart(label, value, suffix=""):
    return {
        "type": "box",
        "layout": "vertical",
        "flex": 1,
        "contents": [
            {"type": "text", "text": label, "size": "xxs", "color": _GRAY, "align": "center"},
            {"type": "text", "text": f"{_fmtScore(value)}{suffix if value is not None else ''}", "size": "xs", "weight": "bold", "color": _DARK, "align": "center"},
        ],
    }


def _baselineNoticeBubble(info):
    if not info:
        return None
    marketDate = info.get("market_feature_date")
    recoDate = info.get("recommendation_date")
    latestDate = info.get("latest_feature_date")
    latestCount = info.get("latest_feature_symbol_count")
    if not latestDate or latestDate == marketDate:
        return None

    return {
        "type": "bubble",
        "size": "kilo",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#111827",
            "paddingAll": "16px",
            "contents": [
                {"type": "text", "text": "資料基準說明", "size": "lg", "weight": "bold", "color": "#FFFFFF"},
                {"type": "text", "text": "避免 partial backfill 誤導全市場推薦", "size": "xs", "color": "#CBD5E1", "margin": "xs", "wrap": True},
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "spacing": "sm",
            "contents": [
                _metricRow("推薦基準", recoDate or "—"),
                _metricRow("完整市場日", marketDate or "—"),
                _metricRow("最新資料日", latestDate),
                _metricRow("最新樣本", f"{latestCount or 0} 檔"),
                {
                    "type": "text",
                    "text": "最新資料日未達全市場樣本門檻，因此只用於個股價格更新，不用來重排全市場推薦。",
                    "size": "xs",
                    "color": _GRAY,
                    "wrap": True,
                    "margin": "sm",
                },
            ],
        },
    }


def _dataFreshnessBox(reco):
    rows = [
        _metricRow("推薦基準", reco.get("trading_date") or "—"),
        _metricRow("價格資料", reco.get("price_source_date") or reco.get("trading_date") or "—"),
        _metricRow("財報期別", reco.get("report_period") or "—"),
        _metricRow("資料源", "TWSE/TPEx/MOPS/FinMind"),
    ]
    return {
        "type": "box",
        "layout": "vertical",
        "backgroundColor": "#F9FAFB",
        "cornerRadius": "8px",
        "paddingAll": "8px",
        "spacing": "xs",
        "contents": [
            {"type": "text", "text": "資料透明度", "size": "xxs", "color": _GRAY, "weight": "bold"},
            *rows,
        ],
    }


def _fmtScore(value):
    if value is None:
        return "—"
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return str(value)
    if numeric.is_integer():
        return str(int(numeric))
    return f"{numeric:.1f}"


def _num(value):
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _fmt(value, suffix=""):
    if value is None:
        return "—"
    try:
        return f"{float(value):.2f}{suffix}"
    except (TypeError, ValueError):
        return f"{value}{suffix}"


def _fmtB(value):
    if value is None:
        return "—"
    try:
        return f"{float(value) / 100_000_000:.1f}億"
    except (TypeError, ValueError):
        return str(value)


def _loads(value, fallback):
    try:
        return json.loads(value or json.dumps(fallback))
    except Exception:
        return fallback
