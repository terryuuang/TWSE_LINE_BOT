_PRIMARY = "#2B5CE6"
_GREEN = "#16A34A"
_RED = "#DC2626"
_GRAY = "#6B7280"
_DARK = "#111827"
_LIGHT_BG = "#F9FAFB"


# 建立手動追蹤清單 Flex Message
def buildPortfolioList(positions):
    if not positions:
        return _buildEmptyBubble()
    if len(positions) == 1:
        return _buildPositionBubble(positions[0])
    bubbles = [_buildPositionBubble(p) for p in positions[:10]]
    return {"type": "carousel", "contents": bubbles}


def buildWatchlistCarousel(rows):
    if not rows:
        return _buildEmptyWatchlistBubble()
    bubbles = [_buildWatchlistBubble(row) for row in rows[:10]]
    return {"type": "carousel", "contents": bubbles}


# 空清單提示
def _buildEmptyBubble():
    return {
        "type": "bubble",
        "size": "kilo",
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "lg",
            "paddingAll": "24px",
            "justifyContent": "center",
            "alignItems": "center",
            "contents": [
                {"type": "text", "text": "尚無手動追蹤", "size": "md", "color": _GRAY, "align": "center"},
                {"type": "text", "text": "未連接券商帳戶，這裡只保存你手動輸入的觀察成本", "size": "xs", "color": "#9CA3AF", "align": "center", "wrap": True},
            ],
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {
                    "type": "button",
                    "action": {"type": "postback", "label": "看今日推薦", "data": "task=reco_today"},
                    "style": "primary",
                    "height": "sm",
                    "color": _PRIMARY,
                },
            ],
        },
    }


def _buildEmptyWatchlistBubble():
    return {
        "type": "bubble",
        "size": "kilo",
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "md",
            "paddingAll": "24px",
            "contents": [
                {"type": "text", "text": "尚無我的最愛", "size": "md", "weight": "bold", "color": _DARK, "align": "center"},
                {"type": "text", "text": "可從推薦卡加入，或輸入「加入最愛 2330」。", "size": "xs", "color": _GRAY, "align": "center", "wrap": True},
            ],
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {
                    "type": "button",
                    "action": {"type": "postback", "label": "看今日推薦", "data": "task=reco_today"},
                    "style": "primary",
                    "height": "sm",
                    "color": _PRIMARY,
                },
            ],
        },
    }


def _buildWatchlistBubble(row):
    symbol = row.get("symbol", "----")
    stockName = row.get("stock_name") or symbol
    closePrice = row.get("close_price")
    tradingDate = row.get("trading_date") or "—"
    ma20 = row.get("ma20")
    ma60 = row.get("ma60")
    rsi = row.get("rsi")
    technicalSource = _technicalSourceLabel(row.get("technical_source"), row.get("technical_days"))
    modelStatus = _modelStatus(row)
    addedDate = _dateOnly(row.get("created_at")) or "—"
    addedReturn = _addedReturn(row.get("added_close_price"), closePrice)
    plan = _watchPlan(closePrice, ma20, ma60, rsi)
    signal, signalColor = _watchSignal(closePrice, ma20, ma60, rsi)

    return {
        "type": "bubble",
        "size": "kilo",
        "header": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "paddingBottom": "8px",
            "contents": [
                {"type": "text", "text": f"{symbol} {stockName}", "size": "md", "weight": "bold", "color": _DARK},
                {"type": "text", "text": signal, "size": "xs", "color": signalColor, "margin": "xs", "wrap": True},
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "paddingAll": "16px",
            "paddingTop": "8px",
            "backgroundColor": _LIGHT_BG,
            "contents": [
                _kvRow("股價", f"{closePrice:,.2f}" if closePrice is not None else "—"),
                _kvRow("價格日期", tradingDate),
                _kvRow("加入日期", addedDate),
                _kvRow("加入後漲跌", addedReturn, _returnColor(addedReturn)),
                _kvRow("MA20 / MA60", f"{_fmt(ma20)} / {_fmt(ma60)}"),
                _kvRow("RSI", _fmt(rsi)),
                _kvRow("技術來源", technicalSource),
                _kvRow("模型狀態", modelStatus),
                _kvRow("情境目標", plan["target"]),
                _kvRow("轉弱價", plan["weak"]),
                _kvRow("失效條件", plan["invalid"]),
            ],
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "paddingAll": "12px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "spacing": "sm",
                    "contents": [
                        _button("個股資訊", f"task=query_stock&symbol={symbol}", "link", _GRAY),
                        _button("AI 分析", f"task=ai_chat&symbol={symbol}", "primary", _PRIMARY),
                    ],
                },
                _button("移除", f"task=watchlist_remove&symbol={symbol}", "secondary", _GRAY),
            ],
        },
    }


# 單張手動追蹤 bubble
def _buildPositionBubble(pos):
    symbol = pos.get("symbol", "----")
    stockName = pos.get("stock_name", symbol)
    avgCost = pos.get("avg_cost", 0)
    quantity = pos.get("quantity", 0)
    strategyType = pos.get("strategy_type", "swing")
    closePrice = pos.get("close_price")

    strategyLabel = "波段" if strategyType == "swing" else "長期"

    returnPct = "—"
    returnColor = _GRAY
    if closePrice and avgCost and avgCost > 0:
        pct = ((closePrice - avgCost) / avgCost) * 100
        returnPct = f"{pct:+.1f}%"
        returnColor = _GREEN if pct >= 0 else _RED

    marketValue = "—"
    if closePrice:
        mv = closePrice * quantity * 1000
        marketValue = f"${mv:,.0f}"

    return {
        "type": "bubble",
        "size": "kilo",
        "header": {
            "type": "box",
            "layout": "horizontal",
            "paddingAll": "16px",
            "paddingBottom": "8px",
            "contents": [
                {
                    "type": "box",
                    "layout": "vertical",
                    "contents": [
                        {"type": "text", "text": f"{symbol} {stockName}", "weight": "bold", "size": "md", "color": _DARK},
                        {"type": "text", "text": strategyLabel, "size": "xs", "color": _GRAY},
                    ],
                },
                {
                    "type": "box",
                    "layout": "vertical",
                    "contents": [
                        {"type": "text", "text": returnPct, "size": "lg", "weight": "bold", "color": returnColor, "align": "end"},
                    ],
                    "justifyContent": "center",
                },
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "paddingAll": "16px",
            "paddingTop": "8px",
            "backgroundColor": _LIGHT_BG,
            "contents": [
                _kvRow("觀察成本", f"{avgCost:,.1f}"),
                _kvRow("現價", f"{closePrice:,.1f}" if closePrice else "—"),
                _kvRow("追蹤張數", str(quantity)),
                _kvRow("估算市值", marketValue),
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
                    "action": {"type": "postback", "label": "個股資訊", "data": f"task=query_stock&symbol={symbol}"},
                    "style": "link",
                    "height": "sm",
                    "color": _GRAY,
                },
                {
                    "type": "button",
                    "action": {"type": "postback", "label": "AI 分析", "data": f"task=ai_chat&symbol={symbol}"},
                    "style": "primary",
                    "height": "sm",
                    "color": _PRIMARY,
                },
            ],
        },
    }


# key-value 列
def _kvRow(label, value, valueColor=None):
    return {
        "type": "box",
        "layout": "horizontal",
        "contents": [
            {"type": "text", "text": label, "size": "xs", "color": _GRAY, "flex": 1},
            {"type": "text", "text": str(value), "size": "sm", "color": valueColor or _DARK, "align": "end", "flex": 2},
        ],
    }


def _button(label, data, style, color):
    return {
        "type": "button",
        "action": {"type": "postback", "label": label, "data": data, "displayText": label},
        "style": style,
        "height": "sm",
        "color": color,
    }


def _watchSignal(closePrice, ma20, ma60, rsi):
    if closePrice is None:
        return "資料不足", _GRAY
    if ma20 is None or ma60 is None or rsi is None:
        return "技術資料不足，先看價格日期", _GRAY
    if ma20 and closePrice >= ma20 and ma60 and closePrice >= ma60:
        if rsi and rsi >= 75:
            return "趨勢偏強，但 RSI 偏熱", _RED
        return "價格站上中長均線", _GREEN
    if ma20 and closePrice < ma20:
        return "跌破 MA20，短線轉弱", _RED
    return "待確認趨勢", _GRAY


def _watchPlan(closePrice, ma20, ma60, rsi):
    if not closePrice:
        return {"target": "—", "weak": "—", "invalid": "價格資料不足"}
    try:
        price = float(closePrice)
    except (TypeError, ValueError):
        return {"target": "—", "weak": "—", "invalid": "價格資料不足"}
    anchors = [float(value) for value in (ma20, ma60) if value and float(value) < price]
    weak = max(anchors) * 0.98 if anchors else price * 0.93
    risk = max(price - weak, price * 0.03)
    target = max(price + risk * (1.5 if rsi and float(rsi) > 72 else 1.8), price * 1.05)
    invalid = "跌破轉弱價或量縮跌破MA20"
    if ma20 is None or ma60 is None:
        invalid = "技術資料不足，先以轉弱價控管"
    return {"target": _fmt(target), "weak": _fmt(weak), "invalid": invalid}


def _technicalSourceLabel(source, days):
    if source == "stock_daily_features":
        return "本地日資料"
    if source == "sqlite":
        return f"本地{days or '—'}日"
    if source == "sqlite_partial":
        return f"本地不足{days or '—'}日"
    if source == "twstock":
        return f"twstock {days or '—'}日"
    return "缺資料"


def _modelStatus(row):
    score = row.get("score_total")
    strategy = row.get("strategy_type")
    recoDate = row.get("recommendation_date")
    if score is None or not strategy:
        return "未進最新推薦"
    label = "波段" if strategy == "swing" else "長投" if strategy == "long_term" else strategy
    try:
        scoreText = f"{float(score):.1f}"
    except (TypeError, ValueError):
        scoreText = str(score)
    return f"{label} {scoreText}｜{recoDate or '—'}"


def _addedReturn(addedPrice, currentPrice):
    if not addedPrice or not currentPrice:
        return "—"
    try:
        pct = (float(currentPrice) - float(addedPrice)) / float(addedPrice) * 100
    except (TypeError, ValueError, ZeroDivisionError):
        return "—"
    return f"{pct:+.1f}%"


def _returnColor(value):
    if not isinstance(value, str) or value == "—":
        return None
    return _GREEN if value.startswith("+") else _RED if value.startswith("-") else None


def _dateOnly(value):
    if not value:
        return None
    return str(value)[:10]


def _fmt(value):
    if value is None:
        return "—"
    try:
        return f"{float(value):,.2f}"
    except (TypeError, ValueError):
        return str(value)
