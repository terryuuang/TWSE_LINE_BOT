import logging
import httpx
from linebot.v3.messaging import (
    ApiClient,
    Configuration,
    MessagingApi,
    PushMessageRequest,
    ReplyMessageRequest,
    TextMessage,
    FlexMessage,
    FlexContainer,
    QuickReply,
    QuickReplyItem,
    PostbackAction,
    MessageAction,
)

from app.config import LINE_CHANNEL_ACCESS_TOKEN

logger = logging.getLogger(__name__)

_config = Configuration(access_token=LINE_CHANNEL_ACCESS_TOKEN)
_loadingClient = httpx.Client(
    timeout=10,
    headers={
        "Authorization": f"Bearer {LINE_CHANNEL_ACCESS_TOKEN}",
        "Content-Type": "application/json",
    },
)


# 取得 MessagingApi 實例
def _getApi():
    client = ApiClient(_config)
    return MessagingApi(client)


# 回覆純文字訊息（可選附帶 quickReplyItems）
def replyText(replyToken, text, quickReplyItems=None):
    msg = TextMessage(text=text)
    if quickReplyItems:
        msg.quick_reply = QuickReply(items=quickReplyItems)
    with ApiClient(_config) as apiClient:
        api = MessagingApi(apiClient)
        api.reply_message(
            ReplyMessageRequest(
                reply_token=replyToken,
                messages=[msg],
            )
        )


# 回覆 Flex Message（傳入 dict 格式的 Flex JSON）
def replyFlex(replyToken, altText, flexDict, quickReplyItems=None):
    container = FlexContainer.from_dict(flexDict)
    flexMsg = FlexMessage(alt_text=altText, contents=container)
    if quickReplyItems:
        flexMsg.quick_reply = QuickReply(items=quickReplyItems)
    with ApiClient(_config) as apiClient:
        api = MessagingApi(apiClient)
        api.reply_message(
            ReplyMessageRequest(
                reply_token=replyToken,
                messages=[flexMsg],
            )
        )


# 主動推送純文字
def pushText(userId, text):
    with ApiClient(_config) as apiClient:
        api = MessagingApi(apiClient)
        api.push_message(
            PushMessageRequest(
                to=userId,
                messages=[TextMessage(text=text)],
            )
        )


# 主動推送 Flex Message
def pushFlex(userId, altText, flexDict, quickReplyItems=None):
    container = FlexContainer.from_dict(flexDict)
    flexMsg = FlexMessage(alt_text=altText, contents=container)
    if quickReplyItems:
        flexMsg.quick_reply = QuickReply(items=quickReplyItems)
    with ApiClient(_config) as apiClient:
        api = MessagingApi(apiClient)
        api.push_message(
            PushMessageRequest(
                to=userId,
                messages=[flexMsg],
            )
        )


# 建立 postback 類型的 QuickReplyItem
def makePostbackQuickReply(label, data, displayText=None):
    action = PostbackAction(label=label, data=data)
    if displayText:
        action.display_text = displayText
    return QuickReplyItem(action=action)


# 建立 message 類型的 QuickReplyItem
def makeMessageQuickReply(label, text):
    return QuickReplyItem(action=MessageAction(label=label, text=text))


def showLoading(userId, seconds=5):
    if not userId:
        return
    seconds = max(5, min(60, int(seconds)))
    if seconds % 5 != 0:
        seconds = 5 * round(seconds / 5)

    try:
        response = _loadingClient.post(
            "https://api.line.me/v2/bot/chat/loading/start",
            json={"chatId": userId, "loadingSeconds": seconds},
        )
        if response.status_code not in (202, 200):
            logger.warning("LINE loading animation 請求失敗：%s %s", response.status_code, response.text[:200])
    except Exception:
        logger.exception("LINE loading animation 請求例外")
