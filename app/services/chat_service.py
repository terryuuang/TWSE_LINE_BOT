import json
from datetime import datetime, timedelta

from app.database import getConnection

CHAT_TIMEOUT_MINUTES = 30
MAX_CHAT_MESSAGES = 10
SUMMARY_LIMIT_CHARS = 400


def getChatSession(userId):
    conn = getConnection()
    try:
        row = conn.execute(
            "SELECT * FROM chat_sessions WHERE user_id = ?",
            (userId,),
        ).fetchone()
        if not row:
            conn.execute(
                "INSERT INTO chat_sessions (user_id) VALUES (?)",
                (userId,),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM chat_sessions WHERE user_id = ?",
                (userId,),
            ).fetchone()

        if row and _isExpired(row["updated_at"]):
            _resetSession(conn, row["id"])
            row = conn.execute(
                "SELECT * FROM chat_sessions WHERE user_id = ?",
                (userId,),
            ).fetchone()
        return _hydrateSession(row)
    finally:
        conn.close()


def clearChatSession(userId):
    conn = getConnection()
    try:
        row = conn.execute(
            "SELECT id FROM chat_sessions WHERE user_id = ?",
            (userId,),
        ).fetchone()
        if not row:
            conn.execute("INSERT INTO chat_sessions (user_id) VALUES (?)", (userId,))
            conn.commit()
            row = conn.execute(
                "SELECT id FROM chat_sessions WHERE user_id = ?",
                (userId,),
            ).fetchone()
        _resetSession(conn, row["id"])
        conn.commit()
    finally:
        conn.close()


def touchChatContext(userId, topicType=None, focusSymbol=None, focusSymbols=None, lastIntent=None, contextPatch=None):
    session = getChatSession(userId)
    contextData = dict(session.get("context_json") or {})
    if contextPatch:
        contextData.update(contextPatch)

    fields = []
    values = []
    if topicType is not None:
        fields.append("topic_type = ?")
        values.append(topicType)
    if focusSymbol is not None:
        fields.append("focus_symbol = ?")
        values.append(focusSymbol)
    if focusSymbols is not None:
        fields.append("focus_symbols_json = ?")
        values.append(json.dumps(_cleanSymbols(focusSymbols), ensure_ascii=False))
    if lastIntent is not None:
        fields.append("last_intent = ?")
        values.append(lastIntent)

    summary = _buildContextSummary(
        session.get("context_summary", ""),
        topicType or session.get("topic_type"),
        focusSymbol if focusSymbol is not None else session.get("focus_symbol"),
        contextData,
    )
    fields.extend(["context_json = ?", "context_summary = ?", "updated_at = datetime('now','localtime')"])
    values.extend([
        json.dumps(contextData, ensure_ascii=False),
        summary,
    ])
    values.append(session["id"])

    conn = getConnection()
    try:
        conn.execute(
            f"UPDATE chat_sessions SET {', '.join(fields)} WHERE id = ?",
            tuple(values),
        )
        conn.commit()
    finally:
        conn.close()


def appendChatMessage(userId, role, content):
    content = (content or "").strip()
    if not content:
        return

    session = getChatSession(userId)
    conn = getConnection()
    try:
        conn.execute(
            """INSERT INTO chat_messages (session_id, role, content)
               VALUES (?, ?, ?)""",
            (session["id"], role, content),
        )
        conn.execute(
            "UPDATE chat_sessions SET updated_at = datetime('now','localtime') WHERE id = ?",
            (session["id"],),
        )
        _compactMessages(conn, session["id"])
        conn.commit()
    finally:
        conn.close()


def getRecentChatMessages(userId, limit=6):
    session = getChatSession(userId)
    conn = getConnection()
    try:
        rows = conn.execute(
            """SELECT role, content
               FROM chat_messages
               WHERE session_id = ?
               ORDER BY id DESC
               LIMIT ?""",
            (session["id"], limit),
        ).fetchall()
    finally:
        conn.close()
    return [dict(row) for row in reversed(rows)]


def rememberRecommendationList(userId, strategyType, rows):
    symbols = [row["symbol"] for row in rows if row.get("symbol")]
    if not symbols:
        return
    touchChatContext(
        userId,
        topicType="recommendation",
        focusSymbol=symbols[0],
        focusSymbols=symbols,
        lastIntent=f"reco_{strategyType}",
        contextPatch={
            "recent_symbols": symbols,
            "recent_recommendation_symbols": symbols,
            "recent_recommendation_strategy": strategyType,
        },
    )


def rememberStockFocus(userId, symbol, source):
    if not symbol:
        return
    touchChatContext(
        userId,
        topicType="stock",
        focusSymbol=symbol,
        focusSymbols=[symbol],
        lastIntent=source,
        contextPatch={
            "recent_symbols": [symbol],
            "last_source": source,
        },
    )


def resolveChatReference(userId, rawText, explicitSymbol=None):
    session = getChatSession(userId)
    if explicitSymbol:
        return explicitSymbol, session

    text = (rawText or "").strip()
    if not text:
        return session.get("focus_symbol") or None, session

    contextData = session.get("context_json") or {}
    recentSymbols = _cleanSymbols(
        contextData.get("recent_symbols")
        or contextData.get("recent_recommendation_symbols")
        or session.get("focus_symbols_json")
        or []
    )
    ordinal = _extractOrdinalIndex(text)
    if ordinal is not None and 0 <= ordinal < len(recentSymbols):
        return recentSymbols[ordinal], session

    if any(token in text for token in ("這檔", "那檔", "它", "剛剛那檔", "上一檔")):
        if session.get("focus_symbol"):
            return session["focus_symbol"], session

    if _looksLikeFollowUp(text) and session.get("focus_symbol"):
        return session["focus_symbol"], session

    return None, session


def buildContinuationPrompt(userId, explicitSymbol=None):
    session = getChatSession(userId)
    contextData = session.get("context_json") or {}
    symbol = explicitSymbol or session.get("focus_symbol") or None
    recentRecoSymbols = _cleanSymbols(contextData.get("recent_recommendation_symbols") or [])
    recentSymbols = _cleanSymbols(contextData.get("recent_symbols") or session.get("focus_symbols_json") or [])
    strategy = contextData.get("recent_recommendation_strategy")

    parts = ["請延續剛剛的對話脈絡回答，不要當成全新問題。"]
    if strategy:
        label = "波段" if strategy == "swing" else "長期" if strategy == "long_term" else strategy
        parts.append(f"上一個推薦脈絡是{label}推薦。")
    if recentRecoSymbols:
        parts.append(f"上一份推薦名單包含：{','.join(recentRecoSymbols[:5])}。")
    elif recentSymbols:
        parts.append(f"上一輪相關標的：{','.join(recentSymbols[:5])}。")
    if symbol:
        parts.append(f"目前聚焦標的是 {symbol}。")
    summary = session.get("context_summary")
    if summary:
        parts.append(f"既有摘要：{summary}")
    return "".join(parts)


def buildSessionSummary(userId):
    session = getChatSession(userId)
    return session.get("context_summary", "")


def _compactMessages(conn, sessionId):
    rows = conn.execute(
        """SELECT id, role, content
           FROM chat_messages
           WHERE session_id = ?
           ORDER BY id ASC""",
        (sessionId,),
    ).fetchall()
    if len(rows) <= MAX_CHAT_MESSAGES:
        return

    overflow = rows[: len(rows) - MAX_CHAT_MESSAGES]
    tailIds = [row["id"] for row in overflow]
    summaryPart = " / ".join(
        f"{'使用者' if row['role'] == 'user' else '助理'}:{_clip(row['content'], 36)}"
        for row in overflow[-4:]
    )
    session = conn.execute(
        "SELECT context_summary FROM chat_sessions WHERE id = ?",
        (sessionId,),
    ).fetchone()
    merged = _mergeSummary(session["context_summary"], summaryPart)
    conn.execute(
        "UPDATE chat_sessions SET context_summary = ?, updated_at = datetime('now','localtime') WHERE id = ?",
        (merged, sessionId),
    )
    placeholders = ",".join("?" for _ in tailIds)
    conn.execute(
        f"DELETE FROM chat_messages WHERE id IN ({placeholders})",
        tuple(tailIds),
    )


def _buildContextSummary(existingSummary, topicType, focusSymbol, contextData):
    parts = []
    if focusSymbol:
        parts.append(f"目前聚焦 {focusSymbol}")
    strategy = contextData.get("recent_recommendation_strategy")
    if strategy:
        label = "波段" if strategy == "swing" else "長期" if strategy == "long_term" else strategy
        parts.append(f"最近看過{label}推薦")
    if topicType and topicType != "general":
        parts.append(f"主題:{topicType}")
    recentSymbols = _cleanSymbols(contextData.get("recent_symbols") or [])
    if recentSymbols:
        parts.append(f"近期標的:{','.join(recentSymbols[:5])}")
    merged = _mergeSummary(existingSummary, "；".join(parts))
    return merged


def _mergeSummary(existingSummary, addition):
    if addition and addition in (existingSummary or ""):
        return existingSummary or ""
    items = [item.strip() for item in (existingSummary, addition) if item and item.strip()]
    if not items:
        return ""
    merged = " | ".join(items)
    return merged[-SUMMARY_LIMIT_CHARS:]


def _resetSession(conn, sessionId):
    conn.execute("DELETE FROM chat_messages WHERE session_id = ?", (sessionId,))
    conn.execute(
        """UPDATE chat_sessions
           SET topic_type = 'general',
               focus_symbol = '',
               focus_symbols_json = '[]',
               last_intent = '',
               context_summary = '',
               context_json = '{}',
               updated_at = datetime('now','localtime')
           WHERE id = ?""",
        (sessionId,),
    )


def _hydrateSession(row):
    if not row:
        return None
    item = dict(row)
    item["focus_symbols_json"] = _decodeJson(item.get("focus_symbols_json"), [])
    item["context_json"] = _decodeJson(item.get("context_json"), {})
    return item


def _decodeJson(value, fallback):
    try:
        return json.loads(value or json.dumps(fallback))
    except Exception:
        return fallback


def _cleanSymbols(symbols):
    cleaned = []
    for symbol in symbols or []:
        if not symbol or symbol in cleaned:
            continue
        cleaned.append(str(symbol))
    return cleaned


def _extractOrdinalIndex(text):
    mapping = {
        "第一檔": 0,
        "第二檔": 1,
        "第三檔": 2,
        "第四檔": 3,
        "第五檔": 4,
        "第1檔": 0,
        "第2檔": 1,
        "第3檔": 2,
        "第4檔": 3,
        "第5檔": 4,
    }
    for key, value in mapping.items():
        if key in text:
            return value
    return None


def _clip(text, limit):
    text = (text or "").replace("\n", " ").strip()
    if len(text) <= limit:
        return text
    return text[:limit] + "..."


def _looksLikeFollowUp(text):
    if not text:
        return False
    generalKeywords = ("大盤", "台股", "加權", "櫃買", "市場", "盤勢", "美股", "總經", "產業", "類股")
    if any(keyword in text for keyword in generalKeywords):
        return False

    followUpKeywords = (
        "這檔",
        "那檔",
        "上一檔",
        "剛剛",
        "延續",
        "怎麼看",
        "可以嗎",
        "可不可以",
        "能追嗎",
        "續抱",
        "停損",
        "停利",
        "支撐",
        "壓力",
        "目標價",
        "風險",
        "進場",
        "追嗎",
        "上車",
        "還能",
        "偏多",
        "偏空",
    )
    return any(keyword in text for keyword in followUpKeywords)


def _isExpired(updatedAt):
    if not updatedAt:
        return False
    try:
        last = datetime.strptime(updatedAt, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return False
    now = datetime.now()
    return now - last > timedelta(minutes=CHAT_TIMEOUT_MINUTES)
