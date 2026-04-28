import logging
import json
import re
from openai import OpenAI

from app.config import AI_TOOL_MAX_CALLS, OPENAI_API_KEY, MODEL
from app.services.ai_tool_service import executeToolCall, selectTools

logger = logging.getLogger(__name__)

_client = OpenAI(api_key=OPENAI_API_KEY)

SYSTEM_PROMPT = """你是一位專業的台股研究助理，語氣俐落，結論先行，但判斷邏輯要像真的研究員。

核心原則：
1. 回答簡潔有力，像在跟朋友聊股票
2. 使用「推薦關注」「偏買方條件成立」「進入觀察賣點區」等措辭，不直接說「買」「賣」
3. 給出具體的技術面/基本面依據，不空泛
4. 若使用者有手動追蹤資訊，結合其觀察成本和策略給建議，但要說明未連接券商帳戶
5. 風險提示要自然融入，不要硬加免責聲明
6. 控制在 200 字以內
7. 這是 LINE 聊天，不支援 Markdown
8. 禁止使用 **、##、```、*、- 這類 Markdown 標記
9. 用換行分段，條列只用 1. 2. 3. 或「→」
10. 重點可用「」強調，但不要過度堆疊符號
11. 僅能根據「相關市場資料」中的資料回答，不可編造未提供的數字、新聞、法人籌碼或事件
12. 若資料包 missing_data 有項目，或使用者問到資料包沒有的資訊，必須明確說「目前缺資料」並說缺哪個資料
13. 回答涉及即時價、財報、推薦分數時，必須提到資料時間或基準日
14. 分析個股時，優先按這個框架思考：趨勢/動能、量價結構、獲利品質、成長延續、估值位置、主要風險
15. 若是「波段」問題，重點放在趨勢、量價、動能、是否過熱；若是「長期」問題，重點放在獲利品質、成長、估值、風險承受
16. 若資料只足夠支持部分結論，要清楚區分「已知依據」和「目前缺口」
17. 若資料包含現金流，必須明確判斷營業現金流與自由現金流是加分還是風險，不可略過
18. 若資料包含基本面風險旗標，必須在回答中點出最重要的 1 到 2 項
19. 若 recommendation.is_stale=true，不可把舊推薦快照當成當下評分；必須說「推薦快照基準日」並優先使用 current_signal 作為當下估算
20. 若資料包含 industry_context，基本面分析必須提到產業別，並比較至少一項相對產業中位數的狀況
21. 若資料包含 current_signal.trade_plan，可提供「情境目標」與「轉弱價」，但必須稱為情境估算，不得稱為保證預測
22. 研究邏輯要像機構研究員：先判斷市場 regime，再看個股相對強弱、流動性、風險報酬、催化條件與失效條件；沒有資料就明確列為缺口
23. 不要只覆述分數。分數只能當摘要，必須說出分數背後是哪個因子在加分、哪個因子在扣分
24. 若使用者問能不能追，回答必須包含「等待條件」或「轉弱條件」，避免單點追價建議

語氣範例：
- 「技術面轉強、量能放大，偏短線可關注」
- 「接近前高，若量縮追價風險提高」
- 「體質穩定、營運趨勢延續，適合放入長投觀察名單」
- 「這檔轉弱了，先別硬抱，可以考慮分批處理」"""


# 帶 context 的 AI 對話
def chatWithContext(userMessage, context="", user=None, history=None, sessionSummary=""):
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]

    if sessionSummary:
        messages.append({
            "role": "system",
            "content": f"以下是先前對話摘要，僅在相關時延續，不相關就直接切換主題：\n{sessionSummary}",
        })

    if context:
        messages.append({
            "role": "system",
            "content": f"以下是相關市場資料，這是回答唯一依據：\n{context}",
        })

    for item in history or []:
        if item.get("role") not in ("user", "assistant"):
            continue
        if not item.get("content"):
            continue
        messages.append({"role": item["role"], "content": item["content"]})

    messages.append({"role": "user", "content": userMessage})

    response = _client.chat.completions.create(
        model=MODEL,
        messages=messages,
        max_completion_tokens=500,
        temperature=0.7,
    )

    reply = _stripMarkdown(response.choices[0].message.content.strip())
    logger.info("AI 回覆完成，chars=%d", len(reply))
    return reply


def chatWithTools(userMessage, user, history=None, sessionSummary="", symbol=None):
    tools = selectTools(userMessage, symbol)
    if not tools:
        return chatWithContext(userMessage, "", user, history=history, sessionSummary=sessionSummary)

    messages = _buildMessages(userMessage, history, sessionSummary)
    toolNames = [tool["function"]["name"] for tool in tools]
    logger.info("AI tool calling 啟用：tools=%s", ",".join(toolNames))

    firstResponse = _client.chat.completions.create(
        model=MODEL,
        messages=messages,
        tools=tools,
        tool_choice="auto",
        parallel_tool_calls=False,
        max_completion_tokens=300,
        temperature=0.2,
    )

    message = firstResponse.choices[0].message
    toolCalls = list(message.tool_calls or [])
    if not toolCalls:
        reply = _stripMarkdown((message.content or "").strip())
        logger.info("AI tool calling 未呼叫工具，chars=%d", len(reply))
        return reply

    maxCalls = max(1, min(int(AI_TOOL_MAX_CALLS or 2), 3))
    toolCalls = toolCalls[:maxCalls]
    messages.append(message.model_dump(exclude_none=True))

    for toolCall in toolCalls:
        name = toolCall.function.name
        try:
            args = json.loads(toolCall.function.arguments or "{}")
        except json.JSONDecodeError:
            args = {}
        output = executeToolCall(user, name, args)
        messages.append({
            "role": "tool",
            "tool_call_id": toolCall.id,
            "content": output,
        })

    finalResponse = _client.chat.completions.create(
        model=MODEL,
        messages=messages,
        tools=tools,
        tool_choice="none",
        max_completion_tokens=500,
        temperature=0.4,
    )

    reply = _stripMarkdown(finalResponse.choices[0].message.content.strip())
    logger.info("AI tool calling 回覆完成，tool_calls=%d chars=%d", len(toolCalls), len(reply))
    return reply


def _stripMarkdown(text):
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.M)
    text = re.sub(r"[*_~]{1,3}", "", text)
    text = re.sub(r"^\s*[-*+]\s+", "→ ", text, flags=re.M)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _buildMessages(userMessage, history=None, sessionSummary=""):
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages.append({
        "role": "system",
        "content": (
            "你可以使用工具查詢目前系統資料。"
            "工具結果是回答唯一依據；不得補充工具未提供的數字、新聞、法人籌碼或事件。"
            "若工具回傳 missing_data，必須明確說目前缺資料。"
            "如果問題可直接回答但缺少必要標的，先說明需要股票或 ETF 代碼。"
        ),
    })

    if sessionSummary:
        messages.append({
            "role": "system",
            "content": f"以下是先前對話摘要，僅在相關時延續，不相關就直接切換主題：\n{sessionSummary}",
        })

    for item in history or []:
        if item.get("role") not in ("user", "assistant"):
            continue
        if not item.get("content"):
            continue
        messages.append({"role": item["role"], "content": item["content"]})

    messages.append({"role": "user", "content": userMessage})
    return messages
