import json
from urllib.parse import quote

from app.config import PUBLIC_BASE_URL

_BLUE = "#2563EB"
_GREEN = "#16A34A"
_RED = "#DC2626"
_DARK = "#0F172A"
_GRAY = "#64748B"
_LIGHT = "#F8FAFC"
_BORDER = "#E2E8F0"


def buildStockOverview(symbol, name, feature, realtime=None, reco=None, view="overview"):
    price = realtime.get("price") if realtime else None
    changePct = realtime.get("change_pct") if realtime else None
    change = realtime.get("change") if realtime else None
    priceColor = _GREEN if (changePct or 0) >= 0 else _RED
    displayPrice = price if price is not None else feature.get("close_price")
    imageUrl = _chartUrl(symbol)

    bodyContents = [
        _priceBlock(displayPrice, change, changePct, realtime),
        _dataFreshnessBox(feature, realtime, reco),
        _metricGrid(feature, view),
        *(_fundamentalFlagBox(feature) or []),
        *(_cashflowBox(feature) or []),
        *(_cashflowNoticeBox(feature) or []),
        *(_eventBox(feature) or []),
        *(_materialEventsBox(feature) or []),
        *(_recoBox(reco) or []),
        {
            "type": "text",
            "text": "資料僅供研究參考，請自行確認流動性與風險。",
            "size": "xs",
            "color": "#94A3B8",
            "wrap": True,
        },
    ]

    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#111827",
            "paddingAll": "18px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": symbol, "size": "xl", "weight": "bold", "color": "#FFFFFF", "flex": 0},
                        {"type": "text", "text": name, "size": "sm", "color": "#CBD5E1", "align": "end", "gravity": "center"},
                    ],
                },
                {
                    "type": "text",
                    "text": _viewLabel(view),
                    "size": "xs",
                    "color": "#93C5FD",
                    "margin": "sm",
                },
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "md",
            "paddingAll": "16px",
            "contents": bodyContents,
        },
        "footer": {
            "type": "box",
            "layout": "horizontal",
            "spacing": "sm",
            "paddingAll": "12px",
            "contents": [
                _button("加入最愛", f"task=watchlist_add&symbol={symbol}", "primary", _BLUE),
                _button("問 AI", f"task=ai_chat&symbol={symbol}", "link", _BLUE),
            ],
        },
    }

    if imageUrl:
        bubble["hero"] = {
            "type": "image",
            "url": imageUrl,
            "size": "full",
            "aspectRatio": "5:3",
            "aspectMode": "cover",
            "backgroundColor": _LIGHT,
        }

    return bubble


def _priceBlock(price, change, changePct, realtime):
    color = _GREEN if (changePct or 0) >= 0 else _RED
    changeText = "—" if change is None or changePct is None else f"{change:+.2f}  {changePct:+.2f}%"
    timeText = realtime.get("time") if realtime else None
    return {
        "type": "box",
        "layout": "vertical",
        "backgroundColor": _LIGHT,
        "cornerRadius": "14px",
        "paddingAll": "14px",
        "spacing": "xs",
        "contents": [
            {
                "type": "box",
                "layout": "horizontal",
                "contents": [
                    {"type": "text", "text": "即時" if realtime else "收盤", "size": "xs", "color": _GRAY, "flex": 0},
                    {"type": "text", "text": _fmt(price), "size": "xxl", "weight": "bold", "color": _DARK, "align": "end"},
                ],
            },
            {"type": "text", "text": changeText, "size": "sm", "weight": "bold", "color": color, "align": "end"},
            {"type": "text", "text": f"更新 {timeText}" if timeText else "使用最新收盤資料", "size": "xs", "color": "#94A3B8", "align": "end"},
        ],
    }


def _dataFreshnessBox(feature, realtime, reco):
    priceDate = feature.get("price_source_date") or feature.get("trading_date") or "—"
    realtimeTime = realtime.get("time") if realtime else None
    rows = [
        ("價格資料", realtimeTime or priceDate),
        ("財報期別", feature.get("report_period") or "—"),
        ("推薦基準", reco.get("trading_date") if reco else "無推薦快照"),
        ("資料源", "TWSE/TPEx/MOPS/FinMind"),
    ]
    return {
        "type": "box",
        "layout": "vertical",
        "backgroundColor": "#F9FAFB",
        "cornerRadius": "8px",
        "paddingAll": "10px",
        "spacing": "xs",
        "contents": [
            {"type": "text", "text": "資料透明度", "size": "xs", "weight": "bold", "color": _GRAY},
            *[_row(label, value) for label, value in rows],
        ],
    }


def _metricGrid(feature, view):
    isEtf = feature.get("stock_type") == "ETF"
    if view == "fundamental":
        if isEtf:
            rows = [
                ("類型", "ETF"),
                ("收盤", _fmt(feature.get("close_price"))),
                ("成交量", _fmtVolume(feature.get("volume"))),
                ("MA5 / MA20", f"{_fmt(feature.get('ma5'))} / {_fmt(feature.get('ma20'))}"),
                ("RSI", _fmt(feature.get("rsi"))),
                ("說明", "ETF 不適用個股 PE/PB、EPS、營收 YoY"),
            ]
        else:
            rows = [
                ("EPS", _fmt(feature.get("eps"))),
                ("PE / PB", f"{_fmt(feature.get('pe'))} / {_fmt(feature.get('pb'))}"),
                ("ROE / ROA", f"{_fmt(feature.get('roe'), '%')} / {_fmt(feature.get('roa'), '%')}"),
                ("毛利 / 營益", f"{_fmt(feature.get('gross_margin'), '%')} / {_fmt(feature.get('operating_margin'), '%')}"),
                ("淨利率", _fmt(feature.get("net_margin"), "%")),
                ("流動比 / 負債比", f"{_fmt(feature.get('current_ratio'), '%')} / {_fmt(feature.get('debt_ratio'), '%')}"),
                ("營業 / 自由現流", f"{_fmtBillions(feature.get('operating_cash_flow'))} / {_fmtBillions(feature.get('free_cash_flow'))}"),
                ("殖利率", _fmt(feature.get("dividend_yield"), "%")),
                ("營收 YoY", _fmt(feature.get("revenue_yoy"), "%")),
                ("每股淨值", _fmt(feature.get("book_value_per_share"))),
                ("財報 / 現流", f"{feature.get('report_period') or '—'} / {feature.get('cash_flow_date') or '—'}"),
            ]
    elif view == "technical":
        rows = [
            ("MA5", _fmt(feature.get("ma5"))),
            ("MA20", _fmt(feature.get("ma20"))),
            ("MA60", _fmt(feature.get("ma60")) if feature.get("ma60") is not None else "需 60 日資料"),
            ("RSI", _fmt(feature.get("rsi"))),
            ("MACD", _fmt(feature.get("macd"))),
            ("成交量", _fmtVolume(feature.get("volume"))),
            ("技術樣本", f"{feature.get('technical_days') or '—'} 日"),
        ]
    else:
        rows = [
            ("收盤", _fmt(feature.get("close_price"))),
            ("成交量", _fmtVolume(feature.get("volume"))),
            ("MA5 / MA20", f"{_fmt(feature.get('ma5'))} / {_fmt(feature.get('ma20'))}"),
            ("RSI", _fmt(feature.get("rsi"))),
        ]
        if isEtf:
            rows.append(("類型", "ETF"))
        else:
            rows.extend([
                ("PE / PB", f"{_fmt(feature.get('pe'))} / {_fmt(feature.get('pb'))}"),
                ("殖利率", _fmt(feature.get("dividend_yield"), "%")),
            ])

    return {
        "type": "box",
        "layout": "vertical",
        "spacing": "sm",
        "contents": [_row(label, value) for label, value in rows],
    }


def _eventBox(feature):
    flags = _loads(feature.get("event_flags_json"), [])
    if not flags:
        return []
    notes = _loads(feature.get("event_notes_json"), [])
    labelMap = {"attention": "注意股", "disposition": "處置股", "halt": "暫停交易"}
    labels = " / ".join(labelMap.get(flag, flag) for flag in flags)
    return [{
        "type": "box",
        "layout": "vertical",
        "backgroundColor": "#FEF2F2",
        "cornerRadius": "12px",
        "paddingAll": "12px",
        "contents": [
            {"type": "text", "text": labels, "size": "sm", "weight": "bold", "color": "#B91C1C"},
            {"type": "text", "text": notes[0] if notes else "交易所公告風險事件", "size": "xs", "color": "#7F1D1D", "wrap": True, "margin": "xs"},
        ],
    }]


def _materialEventsBox(feature):
    events = feature.get("material_events") or []
    notice = feature.get("material_events_notice")
    if not events and not notice:
        return []

    rows = []
    for event in events[:3]:
        dateText = event.get("date") or "—"
        timeText = event.get("time") or ""
        title = event.get("title") or "未提供主旨"
        rows.append({
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "text": f"{dateText} {timeText}".strip(), "size": "xs", "color": "#0F766E"},
                {"type": "text", "text": title, "size": "xs", "color": "#134E4A", "wrap": True},
            ],
        })
    if notice and not rows:
        rows.append({"type": "text", "text": notice, "size": "xs", "color": "#0F766E", "wrap": True})

    return [{
        "type": "box",
        "layout": "vertical",
        "backgroundColor": "#ECFDF5",
        "cornerRadius": "12px",
        "paddingAll": "12px",
        "spacing": "sm",
        "contents": [
            {"type": "text", "text": "近期重大訊息", "size": "sm", "weight": "bold", "color": "#047857"},
            *rows,
            {"type": "text", "text": "來源：MOPS 公開資訊觀測站", "size": "xxs", "color": "#0F766E", "wrap": True},
        ],
    }]


def _fundamentalFlagBox(feature):
    flags = feature.get("fundamental_flags") or []
    if not flags:
        return []
    return [{
        "type": "box",
        "layout": "vertical",
        "backgroundColor": "#FFF7ED",
        "cornerRadius": "12px",
        "paddingAll": "12px",
        "contents": [
            {"type": "text", "text": "基本面風險旗標", "size": "sm", "weight": "bold", "color": "#9A3412"},
            {"type": "text", "text": " / ".join(flags), "size": "xs", "color": "#7C2D12", "wrap": True, "margin": "xs"},
        ],
    }]


def _cashflowBox(feature):
    summary = feature.get("cashflow_summary")
    if not summary:
        return []
    return [{
        "type": "box",
        "layout": "vertical",
        "backgroundColor": "#EFF6FF",
        "cornerRadius": "12px",
        "paddingAll": "12px",
        "contents": [
            {"type": "text", "text": "現金流觀察", "size": "sm", "weight": "bold", "color": "#1D4ED8"},
            {"type": "text", "text": summary, "size": "xs", "color": "#1E3A8A", "wrap": True, "margin": "xs"},
        ],
    }]


def _cashflowNoticeBox(feature):
    notice = feature.get("cashflow_notice")
    if not notice:
        return []
    title = "FinMind 限流中" if feature.get("cashflow_rate_limited") else "現金流補強提醒"
    return [{
        "type": "box",
        "layout": "vertical",
        "backgroundColor": "#FFFBEB",
        "cornerRadius": "12px",
        "paddingAll": "12px",
        "contents": [
            {"type": "text", "text": title, "size": "sm", "weight": "bold", "color": "#B45309"},
            {"type": "text", "text": notice, "size": "xs", "color": "#92400E", "wrap": True, "margin": "xs"},
            {"type": "text", "text": "其餘官方資料仍可使用，現金流欄位暫時以既有快照或空值呈現。", "size": "xs", "color": "#B45309", "wrap": True, "margin": "sm"},
        ],
    }]


def _recoBox(reco):
    if not reco:
        return []
    reasons = _loads(reco.get("reasons_json"), [])
    return [{
        "type": "box",
        "layout": "vertical",
        "borderColor": _BORDER,
        "borderWidth": "1px",
        "cornerRadius": "12px",
        "paddingAll": "12px",
        "contents": [
            _row("研究分數", _fmt(reco.get("score_total"))),
            {"type": "text", "text": reasons[0] if reasons else "符合模型篩選", "size": "xs", "color": _GRAY, "wrap": True, "margin": "xs"},
        ],
    }]


def _row(label, value):
    return {
        "type": "box",
        "layout": "horizontal",
        "contents": [
            {"type": "text", "text": label, "size": "sm", "color": _GRAY, "flex": 2},
            {"type": "text", "text": str(value), "size": "sm", "color": _DARK, "weight": "bold", "align": "end", "flex": 3, "wrap": True},
        ],
    }


def _button(label, data, style, color):
    return {
        "type": "button",
        "action": {"type": "postback", "label": label, "data": data},
        "style": style,
        "height": "sm",
        "color": color,
    }


def _chartUrl(symbol):
    if not PUBLIC_BASE_URL:
        return ""
    return f"{PUBLIC_BASE_URL}/charts/{quote(symbol)}.png"


def _viewLabel(view):
    return {"technical": "技術面", "fundamental": "基本面"}.get(view, "個股總覽")


def _fmt(value, suffix=""):
    if value is None:
        return "—"
    try:
        return f"{float(value):,.2f}{suffix}"
    except (TypeError, ValueError):
        return f"{value}{suffix}"


def _fmtVolume(value):
    if value is None:
        return "—"
    try:
        value = float(value)
    except (TypeError, ValueError):
        return str(value)
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M 股"
    if value >= 1_000:
        return f"{value / 1_000:.0f}K 股"
    return f"{value:.0f} 股"


def _fmtBillions(value):
    if value is None:
        return "—"
    try:
        value = float(value)
    except (TypeError, ValueError):
        return str(value)
    return f"{value / 100_000_000:.2f} 億"


def _loads(value, fallback):
    try:
        return json.loads(value or json.dumps(fallback))
    except Exception:
        return fallback
