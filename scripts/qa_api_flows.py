"""Exercise local API and button-handler flows without sending LINE messages."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from app.main import app
from app.database import getConnection, getLatestFeatureDateStats, getLatestMarketFeatureDate, getOrCreateUser
from app.handlers import portfolio_handler
from app.handlers import reco_handler


def main():
    failures = []
    failures.extend(_checkHealthApi())
    failures.extend(_checkRecoTodayButtonFlow())
    failures.extend(_checkWatchlistButtonFlow())
    failures.extend(_checkDailySummaryButtonFlow())

    if failures:
        print("API QA FAILED")
        for failure in failures:
            print(f"- {failure}")
        raise SystemExit(1)

    print("API QA OK")


def _checkHealthApi():
    client = TestClient(app)
    response = client.get("/health")
    if response.status_code != 200:
        return [f"/health status={response.status_code}"]
    if response.json().get("status") != "ok":
        return [f"/health unexpected body={response.text}"]
    return []


def _checkRecoTodayButtonFlow():
    captured = {}
    originalReplyFlex = reco_handler.replyFlex
    originalReplyText = reco_handler.replyText

    def fakeReplyFlex(replyToken, altText, flexDict, quickReplyItems=None):
        captured["type"] = "flex"
        captured["reply_token"] = replyToken
        captured["alt_text"] = altText
        captured["flex"] = flexDict
        captured["quick_replies"] = quickReplyItems or []

    def fakeReplyText(replyToken, text, quickReplyItems=None):
        captured["type"] = "text"
        captured["reply_token"] = replyToken
        captured["text"] = text
        captured["quick_replies"] = quickReplyItems or []

    reco_handler.replyFlex = fakeReplyFlex
    reco_handler.replyText = fakeReplyText
    try:
        user = getOrCreateUser("qa-api-user", "qa")
        reco_handler.handleReco("qa-reply-token", user, {"source": "postback", "task": "reco_today", "symbol": None, "extra": {}})
    finally:
        reco_handler.replyFlex = originalReplyFlex
        reco_handler.replyText = originalReplyText

    failures = []
    if captured.get("type") != "flex":
        return [f"reco_today did not return flex: {captured}"]

    flex = captured.get("flex") or {}
    texts = _extractTexts(flex)
    requiredTexts = ("資料透明度", "推薦基準", "價格資料")
    for text in requiredTexts:
        if text not in texts:
            failures.append(f"reco_today flex missing {text}")

    latestStats = getLatestFeatureDateStats() or {}
    marketDate = getLatestMarketFeatureDate()
    if latestStats.get("trading_date") and latestStats.get("trading_date") != marketDate:
        if "資料基準說明" not in texts:
            failures.append("reco_today flex missing partial-date baseline notice")
        if str(latestStats.get("trading_date")) not in texts:
            failures.append("reco_today did not expose latest partial feature date")
        if f"{latestStats.get('symbol_count')} 檔" not in texts:
            failures.append("reco_today did not expose latest partial sample count")

    firstReco = _latestRecoSymbol()
    if firstReco:
        latestSymbolDate = _latestSymbolFeatureDate(firstReco)
        if latestSymbolDate and latestSymbolDate not in texts:
            failures.append(f"reco_today did not expose latest price date for {firstReco}: {latestSymbolDate}")

    return failures


def _checkWatchlistButtonFlow():
    user = getOrCreateUser("qa-api-watchlist-user", "qa")
    _seedWatchlist(user["id"], "2330")
    captured = {}
    originalReplyFlex = portfolio_handler.replyFlex
    originalReplyText = portfolio_handler.replyText

    def fakeReplyFlex(replyToken, altText, flexDict, quickReplyItems=None):
        captured["type"] = "flex"
        captured["alt_text"] = altText
        captured["flex"] = flexDict
        captured["quick_replies"] = quickReplyItems or []

    def fakeReplyText(replyToken, text, quickReplyItems=None):
        captured["type"] = "text"
        captured["text"] = text
        captured["quick_replies"] = quickReplyItems or []

    portfolio_handler.replyFlex = fakeReplyFlex
    portfolio_handler.replyText = fakeReplyText
    try:
        portfolio_handler.handlePortfolio(
            "qa-reply-token",
            user,
            {"source": "postback", "task": "watchlist_view", "symbol": None, "extra": {}},
        )
    finally:
        portfolio_handler.replyFlex = originalReplyFlex
        portfolio_handler.replyText = originalReplyText

    failures = []
    if captured.get("type") != "flex":
        return [f"watchlist_view did not return flex: {captured}"]

    texts = _extractTexts(captured.get("flex") or {})
    actions = _extractActions(captured.get("flex") or {})
    for text in ("價格日期", "加入日期", "加入後漲跌", "技術來源", "模型狀態", "情境目標", "轉弱價", "失效條件"):
        if text not in texts:
            failures.append(f"watchlist_view flex missing {text}")
    for label in ("移除", "AI 分析", "個股資訊"):
        if not any(action.get("label") == label for action in actions):
            failures.append(f"watchlist_view flex missing action label {label}")
    if not any(action.get("data") == "task=watchlist_remove&symbol=2330" for action in actions):
        failures.append("watchlist_view missing remove postback action for 2330")
    if not any(_looksLikeIsoDate(text) for text in texts):
        failures.append("watchlist_view did not expose a price date")

    return failures


def _checkDailySummaryButtonFlow():
    from app.handlers import reco_handler

    user = getOrCreateUser("qa-api-summary-user", "qa")
    captured = {}
    originalReplyFlex = reco_handler.replyFlex
    originalReplyText = reco_handler.replyText

    def fakeReplyFlex(replyToken, altText, flexDict, quickReplyItems=None):
        captured["type"] = "flex"
        captured["alt_text"] = altText
        captured["flex"] = flexDict
        captured["quick_replies"] = quickReplyItems or []

    def fakeReplyText(replyToken, text, quickReplyItems=None):
        captured["type"] = "text"
        captured["text"] = text
        captured["quick_replies"] = quickReplyItems or []

    reco_handler.replyFlex = fakeReplyFlex
    reco_handler.replyText = fakeReplyText
    try:
        reco_handler.handleReco(
            "qa-reply-token",
            user,
            {"source": "postback", "task": "daily_summary", "symbol": None, "extra": {}},
        )
    finally:
        reco_handler.replyFlex = originalReplyFlex
        reco_handler.replyText = originalReplyText

    failures = []
    if captured.get("type") != "flex":
        return [f"daily_summary did not return flex: {captured}"]
    texts = _extractTexts(captured.get("flex") or {})
    for text in ("資料覆蓋率", "策略回測摘要"):
        if text not in texts:
            failures.append(f"daily_summary flex missing {text}")
    if not any(text.startswith("市場分層") for text in texts) and "尚無足夠後續價格可評估。" not in texts:
        failures.append("daily_summary missing regime-aware performance or insufficiency notice")
    return failures


def _seedWatchlist(userId, symbol):
    conn = getConnection()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO watchlists (user_id, symbol) VALUES (?, ?)",
            (userId, symbol),
        )
        conn.commit()
    finally:
        conn.close()


def _latestRecoSymbol():
    conn = getConnection()
    try:
        row = conn.execute(
            """SELECT symbol
               FROM recommendation_snapshots
               WHERE strategy_type = 'swing'
                 AND trading_date = (
                     SELECT MAX(trading_date) FROM recommendation_snapshots WHERE strategy_type = 'swing'
                 )
               ORDER BY score_total DESC
               LIMIT 1"""
        ).fetchone()
        return row["symbol"] if row else None
    finally:
        conn.close()


def _latestSymbolFeatureDate(symbol):
    conn = getConnection()
    try:
        row = conn.execute(
            "SELECT MAX(trading_date) AS trading_date FROM stock_daily_features WHERE symbol = ?",
            (symbol,),
        ).fetchone()
        return row["trading_date"] if row else None
    finally:
        conn.close()


def _extractTexts(node):
    texts = []
    if isinstance(node, dict):
        if node.get("type") == "text" and node.get("text") is not None:
            texts.append(str(node["text"]))
        for value in node.values():
            texts.extend(_extractTexts(value))
    elif isinstance(node, list):
        for item in node:
            texts.extend(_extractTexts(item))
    return texts


def _extractActions(node):
    actions = []
    if isinstance(node, dict):
        if isinstance(node.get("action"), dict):
            actions.append(node["action"])
        for value in node.values():
            actions.extend(_extractActions(value))
    elif isinstance(node, list):
        for item in node:
            actions.extend(_extractActions(item))
    return actions


def _looksLikeIsoDate(text):
    text = str(text)
    return len(text) == 10 and text[4] == "-" and text[7] == "-"


if __name__ == "__main__":
    main()
