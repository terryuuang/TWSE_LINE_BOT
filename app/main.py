import io
import logging

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import StreamingResponse
from linebot.v3 import WebhookParser
from linebot.v3.exceptions import InvalidSignatureError
from linebot.v3.webhooks import MessageEvent, PostbackEvent, FollowEvent

from app.config import LINE_CHANNEL_SECRET, PORT, PUBLIC_BASE_URL, RELOAD, validateRequiredConfig
from app.database import initDatabase, getOrCreateUser, cleanupOldData
from app.handlers.task_router import routeMessage
from app.logging_config import setupLogging

setupLogging()
validateRequiredConfig()
logger = logging.getLogger(__name__)

app = FastAPI(title="TWSE LINE Bot")
parser = WebhookParser(LINE_CHANNEL_SECRET)


@app.on_event("startup")
def onStartup():
    initDatabase()
    cleanupOldData()
    _logPublicUrlHints()
    # 啟動排程器（階段八實作）
    from app.scheduler import startScheduler
    startScheduler()
    logger.info("伺服器啟動完成，port=%s", PORT)


@app.post("/callback")
async def callback(request: Request):
    signature = request.headers.get("X-Line-Signature", "")
    body = (await request.body()).decode("utf-8")

    try:
        events = parser.parse(body, signature)
    except InvalidSignatureError:
        raise HTTPException(status_code=400, detail="簽名驗證失敗")

    for event in events:
        try:
            _handleEvent(event)
        except Exception:
            logger.exception("callback_handler_failed event_type=%s", event.__class__.__name__)
            _replyFallbackOnError(event)

    return "OK"


def _logPublicUrlHints():
    if not PUBLIC_BASE_URL:
        logger.warning(
            "PUBLIC_BASE_URL 尚未設定：服務可正常啟動，/health 與 LINE callback 不受影響；"
            "但個股 Flex 卡片不會顯示 K 線圖。PaaS 部署取得 domain 後，請回填 PUBLIC_BASE_URL=https://your-domain"
        )
        return

    logger.info("公開服務網址：%s", PUBLIC_BASE_URL)
    logger.info("LINE Webhook URL 請設定為：%s/callback", PUBLIC_BASE_URL)
    logger.info("健康檢查 URL：%s/health", PUBLIC_BASE_URL)


def _replyFallbackOnError(event):
    replyToken = getattr(event, "reply_token", None)
    if not replyToken:
        return
    try:
        from app.services.line_service import replyText
        replyText(replyToken, "系統暫時無法完成這次操作，請稍後再試。")
    except Exception:
        logger.exception("callback_error_fallback_reply_failed")


# 健康檢查端點
@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/charts/{symbol}.png")
def stockChart(symbol: str):
    from app.services.chart_service import buildCandlestickChartBytes

    imageBytes = buildCandlestickChartBytes(symbol)
    return StreamingResponse(
        io.BytesIO(imageBytes),
        media_type="image/png",
        headers={"Cache-Control": "no-store, max-age=0"},
    )


# 事件分派主函式
def _handleEvent(event):
    # 新追蹤者歡迎訊息
    if isinstance(event, FollowEvent):
        _handleFollow(event)
        return

    if not isinstance(event, (MessageEvent, PostbackEvent)):
        return

    userId = event.source.user_id
    user = getOrCreateUser(userId)

    route = routeMessage(event)
    task = route.get("task")
    replyToken = event.reply_token

    # 若使用者正在多步驟流程中（如手動追蹤），只有在輸入符合目前步驟時才接續。
    # 避免殘留流程把「HI」「問 AI」這類自然對話誤判成張數或策略。
    if task == "ai_chat" and _shouldContinueWorkflow(user["id"], route):
        task = "continue_session"
        route["task"] = task

    logger.info("使用者 %s -> task=%s", userId, task)

    from app.handlers.reco_handler import handleReco
    from app.handlers.portfolio_handler import handlePortfolio
    from app.handlers.alert_handler import handleAlert
    from app.handlers.ai_handler import handleAI
    from app.handlers.query_handler import handleQuery
    from app.services.line_service import replyText, showLoading

    if getattr(event.source, "type", "") == "user":
        showLoading(userId, 5)

    # 依 task 分派到對應 handler
    if task in ("reco_swing", "reco_long", "reco_today"):
        handleReco(replyToken, user, route)

    elif task in ("portfolio_view", "portfolio_add", "portfolio_add_quick", "watchlist_view", "watchlist_add", "watchlist_remove", "workflow_cancel"):
        handlePortfolio(replyToken, user, route)

    elif task == "sell_alerts":
        handleAlert(replyToken, user, route)

    elif task in ("ai_chat", "chat_reset"):
        handleAI(replyToken, user, route)

    elif task == "query_stock":
        handleQuery(replyToken, user, route)

    elif task in ("buy", "sell"):
        handlePortfolio(replyToken, user, route)

    elif task == "compare":
        handleAI(replyToken, user, route)

    elif task == "daily_summary":
        handleReco(replyToken, user, route)

    elif task == "continue_session":
        handlePortfolio(replyToken, user, route)

    else:
        from app.services.line_service import makePostbackQuickReply
        quickReplies = [
            makePostbackQuickReply("今日推薦", "task=reco_today", "今日推薦"),
            makePostbackQuickReply("我的最愛", "task=watchlist_view", "我的最愛"),
            makePostbackQuickReply("問 AI", "task=ai_chat", "問 AI"),
        ]
        replyText(replyToken, "請使用下方選單，或輸入指令：\n查 2330、推薦波段、我的最愛", quickReplies)


# 檢查使用者是否要接續進行中的多步驟 workflow
def _shouldContinueWorkflow(userId, route):
    if route.get("source") != "ai_fallback":
        return False

    rawText = (route.get("raw_text") or "").strip()
    if not rawText:
        return False

    from app.database import getConnection
    conn = getConnection()
    try:
        session = conn.execute(
            """SELECT step FROM ai_sessions
               WHERE user_id = ? AND topic_type = 'add_position'
                 AND updated_at >= datetime('now','localtime','-20 minutes')""",
            (userId,),
        ).fetchone()
    finally:
        conn.close()

    if not session:
        return False

    step = session["step"]
    if step in ("cost", "quantity"):
        try:
            return float(rawText) > 0
        except ValueError:
            return False
    if step == "strategy":
        return rawText in ("波段", "長投", "長期", "swing", "long_term")
    if step == "symbol":
        from app.services.stock_service import resolveStockSymbol
        return resolveStockSymbol(rawText) is not None
    return False


# 新追蹤者歡迎訊息
def _handleFollow(event):
    from app.services.line_service import replyFlex, makePostbackQuickReply
    from app.templates.flex_welcome import buildWelcomeFlex

    userId = event.source.user_id
    getOrCreateUser(userId)

    quickReplies = [
        makePostbackQuickReply("今日推薦", "task=reco_today", "今日推薦"),
        makePostbackQuickReply("每日摘要", "task=daily_summary", "每日摘要"),
        makePostbackQuickReply("我的最愛", "task=watchlist_view", "我的最愛"),
    ]
    replyFlex(event.reply_token, "歡迎使用台股助理", buildWelcomeFlex(), quickReplies)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=PORT, reload=RELOAD)
