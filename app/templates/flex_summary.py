_PRIMARY = "#2B5CE6"
_GREEN = "#16A34A"
_RED = "#DC2626"
_GRAY = "#6B7280"
_DARK = "#111827"
_LIGHT_BG = "#F9FAFB"


# 建立每日摘要 Flex Message
def buildDailySummary(recoCount=0, alertCount=0, posCount=0, marketTrend="—", summaryData=None):
    if summaryData:
        return _buildRichDailySummary(summaryData)

    trendColor = _GREEN if marketTrend == "偏多" else (_RED if marketTrend == "偏空" else _GRAY)

    return {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": _PRIMARY,
            "paddingAll": "20px",
            "contents": [
                {"type": "text", "text": "每日市場摘要", "color": "#FFFFFF", "weight": "bold", "size": "lg"},
                {"type": "text", "text": "Taiwan Stock Daily Brief", "color": "#FFFFFFB3", "size": "xs"},
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "lg",
            "paddingAll": "20px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "大盤趨勢", "size": "sm", "color": _GRAY},
                        {"type": "text", "text": marketTrend, "size": "sm", "weight": "bold", "color": trendColor, "align": "end"},
                    ],
                },
                {"type": "separator", "color": "#E5E7EB"},
                _statRow("推薦標的", f"{recoCount} 檔", _PRIMARY if recoCount > 0 else _GRAY),
                _statRow("手動追蹤", f"{posCount} 檔", _DARK),
                _statRow("風險提示", f"{alertCount} 檔" if alertCount > 0 else "無", _RED if alertCount > 0 else _GREEN),
            ],
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "paddingAll": "16px",
            "contents": [
                {
                    "type": "button",
                    "action": {"type": "postback", "label": "查看推薦", "data": "task=reco_today"},
                    "style": "primary",
                    "height": "sm",
                    "color": _PRIMARY,
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "spacing": "md",
                    "contents": [
                        {
                            "type": "button",
                            "action": {"type": "postback", "label": "我的最愛", "data": "task=watchlist_view"},
                            "style": "link",
                            "height": "sm",
                            "color": _GRAY,
                        },
                        {
                            "type": "button",
                            "action": {"type": "postback", "label": "問 AI", "data": "task=ai_chat"},
                            "style": "link",
                            "height": "sm",
                            "color": _GRAY,
                        },
                    ],
                },
            ],
        },
    }


# 統計列
def _statRow(label, value, valueColor=None):
    return {
        "type": "box",
        "layout": "horizontal",
        "contents": [
            {"type": "text", "text": label, "size": "sm", "color": _GRAY, "flex": 2},
            {"type": "text", "text": value, "size": "sm", "weight": "bold", "color": valueColor or _DARK, "align": "end", "flex": 1},
        ],
    }


def _buildRichDailySummary(data):
    trend = data.get("market_trend") or "—"
    trendColor = _GREEN if trend == "偏多" else (_RED if trend == "偏空" else _GRAY)
    breadth = data.get("breadth") or {}
    avgChange = breadth.get("avg_change_pct")
    avgText = "—" if avgChange is None else f"{avgChange:+.2f}%"
    recommendations = data.get("recommendations") or []
    longRows = data.get("long_term") or []

    contents = [
        _statusBox(data, trend, trendColor, avgText),
        {"type": "separator", "color": "#E5E7EB"},
        _sectionTitle("盤勢溫度"),
        _statRow("上漲 / 下跌", f"{breadth.get('up_count', 0)} / {breadth.get('down_count', 0)}", trendColor),
        _statRow("樣本平均漲跌", avgText, trendColor),
        {"type": "text", "text": breadth.get("note") or "—", "size": "xs", "color": _GRAY, "wrap": True},
        {"type": "separator", "color": "#E5E7EB"},
        _sectionTitle("資料覆蓋率"),
    ]
    contents.extend(_coverageRows(data.get("data_coverage") or {}))
    contents.extend([
        {"type": "separator", "color": "#E5E7EB"},
        _sectionTitle("今日關注"),
    ])

    contents.extend(_stockRows(recommendations, showReason=True))
    contents.extend([
        {"type": "separator", "color": "#E5E7EB"},
        _sectionTitle("策略回測摘要"),
    ])
    contents.extend(_performanceRows(data.get("strategy_performance") or {}))
    contents.extend([
        {"type": "separator", "color": "#E5E7EB"},
        _sectionTitle("長投基本面亮點"),
    ])
    contents.extend(_stockRows(longRows, showFundamental=True))

    if not recommendations and not longRows:
        contents.append({"type": "text", "text": "目前推薦資料不足，請先執行 ETL 與評分。", "size": "sm", "color": _GRAY, "wrap": True})

    return {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": _PRIMARY,
            "paddingAll": "18px",
            "contents": [
                {"type": "text", "text": "市場摘要", "color": "#FFFFFF", "weight": "bold", "size": "lg"},
                {"type": "text", "text": f"{data.get('market_status', '—')}｜{data.get('as_of', '—')}", "color": "#FFFFFFCC", "size": "xs"},
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "md",
            "paddingAll": "18px",
            "contents": contents,
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "paddingAll": "14px",
            "contents": [
                {
                    "type": "button",
                    "action": {"type": "postback", "label": "查看推薦", "data": "task=reco_today"},
                    "style": "primary",
                    "height": "sm",
                    "color": _PRIMARY,
                },
                {
                    "type": "button",
                    "action": {"type": "postback", "label": "長期推薦", "data": "task=reco_long"},
                    "style": "link",
                    "height": "sm",
                    "color": _GRAY,
                },
            ],
        },
    }


def _statusBox(data, trend, trendColor, avgText):
    return {
        "type": "box",
        "layout": "vertical",
        "backgroundColor": _LIGHT_BG,
        "cornerRadius": "12px",
        "paddingAll": "12px",
        "spacing": "sm",
        "contents": [
            _statRow("狀態", data.get("market_status", "—"), _DARK),
            _statRow("趨勢", trend, trendColor),
            _statRow("資料基準", data.get("latest_date", "—"), _DARK),
            _statRow("平均漲跌", avgText, trendColor),
        ],
    }


def _sectionTitle(text):
    return {"type": "text", "text": text, "size": "sm", "weight": "bold", "color": _DARK}


def _stockRows(rows, showReason=False, showFundamental=False):
    if not rows:
        return [{"type": "text", "text": "目前沒有足夠資料。", "size": "xs", "color": _GRAY}]

    contents = []
    for row in rows[:3]:
        title = f"{row.get('symbol')} {row.get('stock_name')}"
        sub = ""
        if showFundamental:
            sub = (
                f"{row.get('report_period') or '最新財報'}｜EPS {_fmt(row.get('eps'))}｜"
                f"PE {_fmt(row.get('pe'))}｜淨利率 {_fmt(row.get('net_margin'), '%')}｜"
                f"營收YoY {_fmt(row.get('revenue_yoy'), '%')}"
            )
        elif showReason:
            reasons = row.get("reasons") or []
            sub = reasons[0] if reasons else f"分數 {row.get('score_total', '—')}"
        contents.append({
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "text": title, "size": "sm", "weight": "bold", "color": _DARK},
                {"type": "text", "text": sub or "—", "size": "xs", "color": _GRAY, "wrap": True},
            ],
        })
    return contents


def _performanceRows(performance):
    strategies = performance.get("strategies") or {}
    if not strategies:
        return [{
            "type": "text",
            "text": performance.get("missing_data") or "尚無足夠後續價格可評估。",
            "size": "xs",
            "color": _GRAY,
            "wrap": True,
        }]

    horizon = performance.get("horizon_days") or 5
    evaluatedDate = performance.get("evaluated_date") or "—"
    regime = performance.get("regime") or {}
    regimeText = regime.get("label") or "—"
    if regime.get("avg_change_pct") is not None:
        regimeText = f"{regimeText} {regime.get('avg_change_pct'):+.2f}%｜漲跌 {regime.get('up_down', '—')}"
    rows = [
        {"type": "text", "text": f"評估快照 {evaluatedDate}｜{horizon}日後表現", "size": "xs", "color": _GRAY, "wrap": True},
        {"type": "text", "text": f"市場分層 {regimeText}", "size": "xs", "color": _GRAY, "wrap": True},
    ]
    for strategy, item in strategies.items():
        label = "波段" if strategy == "swing" else "長投" if strategy == "long_term" else strategy
        rows.append(_statRow(
            label,
            f"命中 {_fmt(item.get('hit_rate'), '%')}｜均報 {_signed(item.get('avg_return'))}",
            _GREEN if (item.get("avg_return") or 0) >= 0 else _RED,
        ))
    return rows


def _coverageRows(coverage):
    if coverage.get("missing_data"):
        return [{"type": "text", "text": coverage["missing_data"], "size": "xs", "color": _GRAY, "wrap": True}]
    return [
        _statRow("市場樣本", f"{coverage.get('total', 0)} 檔", _DARK),
        _statRow("技術覆蓋", _fmt(coverage.get("technical_pct"), "%"), _DARK),
        _statRow("基本面覆蓋", _fmt(coverage.get("fundamental_pct"), "%"), _DARK),
        _statRow("現金流覆蓋", _fmt(coverage.get("cashflow_pct"), "%"), _DARK),
        _statRow("事件旗標", f"{coverage.get('event_count', 0)} 檔", _DARK),
    ]


def _signed(value):
    if value is None:
        return "—"
    try:
        return f"{float(value):+.2f}%"
    except (TypeError, ValueError):
        return str(value)


def _fmt(value, suffix=""):
    if value is None:
        return "—"
    try:
        return f"{float(value):.2f}{suffix}"
    except (TypeError, ValueError):
        return f"{value}{suffix}"
