import re
import logging
from urllib.parse import parse_qs

logger = logging.getLogger(__name__)

# 固定文字指令的正規表達式對照表
COMMAND_PATTERNS = [
    (re.compile(r"^查\s*(\S{1,20})$"), "query_stock"),
    (re.compile(r"^買入\s*(\d{4,6})\s+([\d.]+)\s+(\d+)\s*張?$"), "buy"),
    (re.compile(r"^賣出\s*(\d{4,6})\s+([\d.]+)\s+(\d+)\s*張?$"), "sell"),
    (re.compile(r"^比較\s*(\d{4,6})\s+(和|跟|vs\.?|VS\.?|\s)\s*(\d{4,6})$"), "compare"),
    (re.compile(r"^(新增持股|新增追蹤)\s*(\d{4,6})$"), "portfolio_add_quick"),
    (re.compile(r"^(加入自選|加入最愛)\s*(\S{1,20})$"), "watchlist_add"),
    (re.compile(r"^(刪除自選|移除最愛)\s*(\S{1,20})$"), "watchlist_remove"),
    (re.compile(r"^(自選股|觀察清單|watchlist|我的最愛|最愛清單)$"), "watchlist_view"),
    (re.compile(r"^(我的持股|持股清單|手動追蹤)$"), "portfolio_view"),
    (re.compile(r"^(今日推薦|推薦)$"), "reco_today"),
    (re.compile(r"^(推薦波段|波段推薦)$"), "reco_swing"),
    (re.compile(r"^(推薦長投|長投推薦|推薦長期|長期推薦)$"), "reco_long"),
    (re.compile(r"^(賣出警示|告警)$"), "sell_alerts"),
    (re.compile(r"^(每日摘要|今日摘要|市場摘要)$"), "daily_summary"),
    (re.compile(r"^(清空對話|重設對話|重設上下文|清除上下文)$"), "chat_reset"),
    (re.compile(r"^(取消新增|取消記錄|取消流程)$"), "workflow_cancel"),
    (re.compile(r"^(問AI|問 AI|AI助理|AI)$"), "ai_chat"),
]


# 解析 postback data 字串（第一層路由）
def parsePostback(data):
    params = parse_qs(data)
    task = params.get("task", [None])[0]
    symbol = params.get("symbol", [None])[0]
    extra = {k: v[0] for k, v in params.items() if k not in ("task", "symbol")}
    return task, symbol, extra


# 比對文字指令（第二層路由）
def matchTextCommand(text):
    text = text.strip()
    for pattern, command in COMMAND_PATTERNS:
        m = pattern.match(text)
        if m:
            return command, m.groups()
    return None, None


# 三層任務路由主函式
def routeMessage(event):
    from linebot.v3.webhooks import PostbackEvent, MessageEvent

    # 第一層：postback 事件
    if isinstance(event, PostbackEvent):
        task, symbol, extra = parsePostback(event.postback.data)
        logger.info("Postback 路由 -> task=%s symbol=%s", task, symbol)
        return {
            "source": "postback",
            "task": task,
            "symbol": symbol,
            "extra": extra,
        }

    # 第二層：固定文字指令
    if isinstance(event, MessageEvent) and event.message.type == "text":
        text = event.message.text.strip()
        command, groups = matchTextCommand(text)
        if command:
            logger.info("文字指令路由 -> command=%s groups=%s", command, groups)
            return {
                "source": "text_command",
                "task": command,
                "groups": groups,
                "raw_text": text,
            }

        # 第三層：fallback 到 AI
        logger.info("Fallback 到 AI -> text_length=%d", len(text))
        return {
            "source": "ai_fallback",
            "task": "ai_chat",
            "raw_text": text,
        }

    return {"source": "unknown", "task": None}
