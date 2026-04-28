import logging

from app.services.line_service import replyText, replyFlex, makePostbackQuickReply, makeMessageQuickReply
from app.config import AI_TOOL_CALLING_ENABLED
from app.services.ai_service import chatWithContext, chatWithTools
from app.services.ai_tool_service import shouldUseToolCalling
from app.services.stock_service import resolveStockSymbol
from app.services.ai_context_service import buildGroundedContext, contextToPrompt, extractExplicitSymbol
from app.services.chat_service import (
    appendChatMessage,
    buildContinuationPrompt,
    buildSessionSummary,
    clearChatSession,
    getRecentChatMessages,
    rememberStockFocus,
    resolveChatReference,
    touchChatContext,
)
from app.templates.flex_ai import buildAIAnswerFlex

logger = logging.getLogger(__name__)

# AI 問答主 handler
def handleAI(replyToken, user, route):
    if route.get("task") == "chat_reset":
        clearChatSession(user["id"])
        quickReplies = [
            makePostbackQuickReply("今日推薦", "task=reco_today", "今日推薦"),
            makePostbackQuickReply("我的最愛", "task=watchlist_view", "我的最愛"),
        ]
        replyText(replyToken, "對話上下文已清空。\n現在可以直接重新問新的問題。", quickReplies)
        return

    rawText = route.get("raw_text", "")
    symbol = route.get("symbol") or route.get("extra", {}).get("symbol")
    task = route.get("task")

    if _isChatEntryPoint(route, rawText, symbol):
        quickReplies = [
            makeMessageQuickReply("今天大盤怎麼看", "今天大盤怎麼看"),
            makeMessageQuickReply("清空對話", "清空對話"),
            makePostbackQuickReply("今日推薦", "task=reco_today", "今日推薦"),
            makePostbackQuickReply("我的最愛", "task=watchlist_view", "我的最愛"),
        ]
        replyText(replyToken, "可以直接輸入問題，我會依照目前對話脈絡回答。\n例如：今天大盤怎麼看、第二檔適合追嗎、台積電長投如何。", quickReplies)
        return

    if not symbol:
        symbol = extractExplicitSymbol(rawText)
    symbol = resolveStockSymbol(symbol) if symbol else None
    symbol, _session = resolveChatReference(user["id"], rawText, symbol)
    symbol = resolveStockSymbol(symbol) if symbol else None
    isContinuation = _isContinuationRequest(rawText)

    # 若是比較任務，取兩個代碼
    if task == "compare":
        groups = route.get("groups", ())
        symbols = [g for g in groups if g and g.isdigit()]
        if len(symbols) >= 2:
            rawText = f"比較 {symbols[0]} 和 {symbols[1]}，哪個比較適合投資？"
            symbol = symbols[0]

    if route.get("source") == "postback" and symbol and not rawText.strip():
        rawText = f"請分析 {symbol}，延續剛剛的脈絡回答。"
    elif isContinuation:
        rawText = buildContinuationPrompt(user["id"], symbol)
    rawText = rawText.strip() or _buildFallbackPrompt(symbol)

    history = getRecentChatMessages(user["id"], limit=6)
    sessionSummary = buildSessionSummary(user["id"])
    useTools = AI_TOOL_CALLING_ENABLED and shouldUseToolCalling(rawText, symbol)

    quickReplies = [
        makeMessageQuickReply("延續剛剛", "延續剛剛"),
        makeMessageQuickReply("清空對話", "清空對話"),
        makePostbackQuickReply("今日推薦", "task=reco_today", "今日推薦"),
        makePostbackQuickReply("我的最愛", "task=watchlist_view", "我的最愛"),
    ]
    if symbol:
        quickReplies.insert(0, makePostbackQuickReply(f"查 {symbol}", f"task=query_stock&symbol={symbol}", f"查 {symbol}"))

    try:
        appendChatMessage(user["id"], "user", rawText)
        touchChatContext(
            user["id"],
            topicType="stock" if symbol else "general",
            focusSymbol=symbol if symbol else None,
            focusSymbols=[symbol] if symbol else None,
            lastIntent=task or "ai_chat",
            contextPatch={"recent_symbols": [symbol]} if symbol else None,
        )
        if useTools:
            try:
                reply = chatWithTools(rawText, user, history=history, sessionSummary=sessionSummary, symbol=symbol)
            except Exception:
                logger.exception("AI tool calling 失敗，改用 deterministic context")
                groundedContext = buildGroundedContext(user, rawText, symbol)
                context = contextToPrompt(groundedContext)
                reply = chatWithContext(rawText, context, user, history=history, sessionSummary=sessionSummary)
        else:
            # 資料先行：先查 DB/API，再把有時間戳的資料包交給 LLM。
            groundedContext = buildGroundedContext(user, rawText, symbol)
            context = contextToPrompt(groundedContext)
            reply = chatWithContext(rawText, context, user, history=history, sessionSummary=sessionSummary)
        appendChatMessage(user["id"], "assistant", reply)
        if symbol:
            rememberStockFocus(user["id"], symbol, "ai_chat")
        replyFlex(replyToken, "AI 分析", buildAIAnswerFlex(reply, symbol), quickReplies)
    except Exception:
        logger.exception("AI 服務呼叫失敗")
        replyText(replyToken, "AI 助理暫時無法回應，請稍後再試。", quickReplies)


def _buildFallbackPrompt(symbol):
    if symbol:
        return f"延續剛剛關於 {symbol} 的分析。"
    return "延續剛剛的話題回答。"


def _isContinuationRequest(text):
    return (text or "").strip() in ("延續剛剛", "繼續", "接著說", "剛剛那個繼續")


def _isChatEntryPoint(route, rawText, symbol):
    if symbol:
        return False
    text = (rawText or "").strip()
    if route.get("source") == "postback" and not text:
        return True
    return text in ("問AI", "問 AI", "AI助理", "AI")
