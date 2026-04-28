_PRIMARY = "#1F3A8A"
_ACCENT = "#0F766E"
_DARK = "#0F172A"
_GRAY = "#64748B"


def buildWelcomeFlex():
    return {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": _DARK,
            "paddingAll": "20px",
            "contents": [
                {"type": "text", "text": "台股助理", "weight": "bold", "size": "xl", "color": "#FFFFFF"},
                {"type": "text", "text": "推薦、最愛清單、提醒、AI 一次整合", "size": "sm", "color": "#CBD5E1", "margin": "sm"},
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "lg",
            "paddingAll": "20px",
            "contents": [
                _featureRow("今日推薦", "每日波段與長期名單"),
                _featureRow("查個股", "支援輸入代碼或名稱"),
                _featureRow("我的最愛", "建立最多 20 檔觀察清單"),
                _featureRow("手動追蹤", "可選擇記錄觀察成本，不連券商帳戶"),
                _featureRow("問 AI", "把目前查看標的一起帶進分析"),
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
                    "style": "primary",
                    "color": _PRIMARY,
                    "action": {"type": "postback", "label": "查看今日推薦", "data": "task=reco_today"},
                },
                {
                    "type": "button",
                    "style": "secondary",
                    "color": _ACCENT,
                    "action": {"type": "postback", "label": "開始查個股", "data": "task=query_stock", "inputOption": "openKeyboard", "fillInText": "查 台積電"},
                },
            ],
        },
    }


def _featureRow(title, desc):
    return {
        "type": "box",
        "layout": "vertical",
        "spacing": "xs",
        "contents": [
            {"type": "text", "text": title, "weight": "bold", "size": "sm", "color": _DARK},
            {"type": "text", "text": desc, "size": "xs", "color": _GRAY, "wrap": True},
        ],
    }
