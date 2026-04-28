import json
from datetime import date

from app.services.line_service import replyText, replyFlex, makePostbackQuickReply
from app.templates.flex_portfolio import buildPortfolioList, buildWatchlistCarousel
from app.database import getConnection, getLatestRecommendationDate
from app.services.stock_service import getRecentTechnicalSnapshot, getStockName, resolveStockSymbol


# 我的最愛與手動追蹤主 handler
def handlePortfolio(replyToken, user, route):
    task = route.get("task")

    if task == "portfolio_view":
        _replyPortfolioView(replyToken, user)
    elif task == "watchlist_view":
        _replyWatchlistView(replyToken, user)
    elif task == "watchlist_add":
        _handleWatchlistAdd(replyToken, user, route)
    elif task == "watchlist_remove":
        _handleWatchlistRemove(replyToken, user, route)
    elif task == "workflow_cancel":
        _cancelWorkflow(replyToken, user)
    elif task == "portfolio_add":
        symbol = route.get("symbol") or route.get("extra", {}).get("symbol")
        _startAddFlow(replyToken, user, symbol)
    elif task == "portfolio_add_quick":
        groups = route.get("groups", ())
        symbol = groups[-1] if groups else None
        _startAddFlow(replyToken, user, symbol)
    elif task == "buy":
        _handleQuickBuy(replyToken, user, route)
    elif task == "sell":
        _handleQuickSell(replyToken, user, route)
    else:
        _continueAddFlow(replyToken, user, route)


# 顯示使用者所有持倉
def _replyPortfolioView(replyToken, user):
    conn = getConnection()
    try:
        rows = conn.execute(
            """SELECT p.*, f.close_price
               FROM positions p
               LEFT JOIN stock_daily_features f
                 ON f.symbol = p.symbol
                 AND f.trading_date = (
                     SELECT MAX(trading_date) FROM stock_daily_features
                     WHERE symbol = p.symbol
                 )
               WHERE p.user_id = ? AND p.status = 'open'
               ORDER BY p.created_at DESC""",
            (user["id"],),
        ).fetchall()
    finally:
        conn.close()

    quickReplies = [
        makePostbackQuickReply("新增追蹤", "task=portfolio_add", "新增追蹤"),
        makePostbackQuickReply("我的最愛", "task=watchlist_view", "我的最愛"),
        makePostbackQuickReply("追蹤提醒", "task=sell_alerts", "追蹤提醒"),
        makePostbackQuickReply("今日推薦", "task=reco_today", "今日推薦"),
    ]

    if not rows:
        replyText(replyToken, "目前沒有手動追蹤紀錄。\n可輸入「新增追蹤 2330」記錄自己的觀察成本。", quickReplies)
        return

    items = []
    for row in rows:
        item = dict(row)
        item["stock_name"] = item.get("stock_name") or getStockName(item["symbol"])
        items.append(item)
    flexDict = buildPortfolioList(items)
    replyFlex(replyToken, "手動追蹤", flexDict, quickReplies)


# 啟動多步驟手動追蹤流程
def _startAddFlow(replyToken, user, symbol=None):
    conn = getConnection()
    try:
        conn.execute("DELETE FROM ai_sessions WHERE user_id = ? AND topic_type = 'add_position'", (user["id"],))
        stepData = {}
        currentStep = "symbol"
        if symbol:
            stepData["symbol"] = symbol
            currentStep = "cost"
        conn.execute(
            """INSERT INTO ai_sessions (user_id, topic_type, step, step_data)
               VALUES (?, 'add_position', ?, ?)""",
            (user["id"], currentStep, json.dumps(stepData)),
        )
        conn.commit()
    finally:
        conn.close()

    if currentStep == "symbol":
        replyText(replyToken, "請輸入股票代碼（例如：2330）")
    else:
        replyText(replyToken, f"新增追蹤 {symbol}\n請輸入觀察成本（例如：980）")


# 接續多步驟流程
def _continueAddFlow(replyToken, user, route):
    rawText = route.get("raw_text", "").strip()
    conn = getConnection()
    try:
        session = conn.execute(
            """SELECT * FROM ai_sessions
               WHERE user_id = ? AND topic_type = 'add_position'""",
            (user["id"],),
        ).fetchone()
    finally:
        conn.close()

    if not session:
        replyText(replyToken, "請使用「新增追蹤」開始記錄。")
        return

    step = session["step"]
    stepData = json.loads(session["step_data"])

    if step == "symbol":
        symbol = resolveStockSymbol(rawText)
        if not symbol:
            replyText(replyToken, "請輸入正確的股票代碼或名稱，例如：2330、台積電")
            return
        stepData["symbol"] = symbol
        _updateSession(user["id"], "cost", stepData)
        replyText(replyToken, f"股票代碼：{symbol} {getStockName(symbol)}\n請輸入觀察成本")

    elif step == "cost":
        try:
            cost = float(rawText)
        except ValueError:
            replyText(replyToken, "請輸入正確的價格數字")
            return
        stepData["cost"] = cost
        _updateSession(user["id"], "quantity", stepData)
        replyText(replyToken, f"買入價：{cost}\n請輸入張數")

    elif step == "quantity":
        try:
            qty = float(rawText)
        except ValueError:
            replyText(replyToken, "請輸入正確的張數")
            return
        stepData["quantity"] = qty
        _updateSession(user["id"], "strategy", stepData)
        replyText(replyToken, f"張數：{qty}\n請選擇策略類型：\n• 波段\n• 長投")

    elif step == "strategy":
        if rawText in ("波段", "swing"):
            strategyType = "swing"
        elif rawText in ("長投", "long_term", "長期"):
            strategyType = "long_term"
        else:
            replyText(replyToken, "請輸入「波段」或「長投」")
            return
        stepData["strategy"] = strategyType
        _savePosition(user, stepData)
        label = "波段" if strategyType == "swing" else "長期"
        quickReplies = [
            makePostbackQuickReply("查看追蹤", "task=portfolio_view", "手動追蹤"),
            makePostbackQuickReply("繼續新增", "task=portfolio_add", "新增追蹤"),
            makePostbackQuickReply("今日推薦", "task=reco_today", "今日推薦"),
        ]
        replyText(
            replyToken,
            f"手動追蹤新增完成\n\n"
            f"代碼：{stepData['symbol']} {getStockName(stepData['symbol'])}\n"
            f"觀察成本：{stepData['cost']}\n"
            f"追蹤張數：{stepData['quantity']}\n"
            f"策略：{label}\n\n"
            f"這是手動紀錄，未連接券商帳戶。",
            quickReplies,
        )


# 更新 session 狀態
def _updateSession(userId, nextStep, stepData):
    conn = getConnection()
    try:
        conn.execute(
            """UPDATE ai_sessions SET step = ?, step_data = ?, updated_at = datetime('now','localtime')
               WHERE user_id = ? AND topic_type = 'add_position'""",
            (nextStep, json.dumps(stepData), userId),
        )
        conn.commit()
    finally:
        conn.close()


# 將手動追蹤寫入 DB
def _savePosition(user, stepData):
    conn = getConnection()
    try:
        stockName = getStockName(stepData["symbol"])
        conn.execute(
            """INSERT INTO positions (user_id, symbol, stock_name, strategy_type, avg_cost, quantity, bought_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                user["id"],
                stepData["symbol"],
                stockName,
                stepData["strategy"],
                stepData["cost"],
                stepData["quantity"],
                date.today().isoformat(),
            ),
        )
        conn.execute(
            """INSERT INTO transactions (user_id, symbol, action, price, quantity, traded_at)
               VALUES (?, ?, 'buy', ?, ?, ?)""",
            (
                user["id"],
                stepData["symbol"],
                stepData["cost"],
                stepData["quantity"],
                date.today().isoformat(),
            ),
        )
        conn.execute(
            "DELETE FROM ai_sessions WHERE user_id = ? AND topic_type = 'add_position'",
            (user["id"],),
        )
        conn.commit()
    finally:
        conn.close()


def _cancelWorkflow(replyToken, user):
    conn = getConnection()
    try:
        conn.execute(
            "DELETE FROM ai_sessions WHERE user_id = ? AND topic_type = 'add_position'",
            (user["id"],),
        )
        conn.commit()
    finally:
        conn.close()

    quickReplies = [
        makePostbackQuickReply("今日推薦", "task=reco_today", "今日推薦"),
        makePostbackQuickReply("問 AI", "task=ai_chat", "問 AI"),
    ]
    replyText(replyToken, "已取消新增追蹤流程。\n你可以直接聊天或使用下方功能。", quickReplies)


# 快速新增手動觀察紀錄
def _handleQuickBuy(replyToken, user, route):
    groups = route.get("groups", ())
    if len(groups) < 3:
        replyText(replyToken, "格式：買入 2330 980 1張\n此為手動觀察紀錄，不會連接券商下單。")
        return
    symbol, price, qty = groups[0], float(groups[1]), float(groups[2])
    stepData = {"symbol": symbol, "cost": price, "quantity": qty, "strategy": "swing"}
    _savePosition(user, stepData)
    quickReplies = [
        makePostbackQuickReply("查看追蹤", "task=portfolio_view", "手動追蹤"),
        makePostbackQuickReply("今日推薦", "task=reco_today", "今日推薦"),
    ]
    replyText(
        replyToken,
        f"手動觀察紀錄完成\n代碼：{symbol} {getStockName(symbol)}  觀察成本：{price}  張數：{qty}\n此功能未連接券商帳戶，不代表實際下單。",
        quickReplies,
    )


# 快速更新手動觀察紀錄
def _handleQuickSell(replyToken, user, route):
    groups = route.get("groups", ())
    if len(groups) < 3:
        replyText(replyToken, "格式：賣出 2330 1020 1張\n此為手動觀察紀錄，不會連接券商下單。")
        return
    symbol, price, qty = groups[0], float(groups[1]), float(groups[2])
    conn = getConnection()
    try:
        conn.execute(
            """INSERT INTO transactions (user_id, symbol, action, price, quantity, traded_at)
               VALUES (?, ?, 'sell', ?, ?, date('now','localtime'))""",
            (user["id"], symbol, price, qty),
        )
        pos = conn.execute(
            """SELECT id, quantity FROM positions
               WHERE user_id = ? AND symbol = ? AND status = 'open'
               ORDER BY created_at ASC LIMIT 1""",
            (user["id"], symbol),
        ).fetchone()
        if pos:
            remaining = pos["quantity"] - qty
            if remaining <= 0:
                conn.execute("UPDATE positions SET status='closed', updated_at=datetime('now','localtime') WHERE id=?", (pos["id"],))
            else:
                conn.execute("UPDATE positions SET quantity=?, updated_at=datetime('now','localtime') WHERE id=?", (remaining, pos["id"]))
        conn.commit()
    finally:
        conn.close()

    quickReplies = [
        makePostbackQuickReply("查看追蹤", "task=portfolio_view", "手動追蹤"),
    ]
    replyText(
        replyToken,
        f"手動觀察紀錄已更新\n代碼：{symbol} {getStockName(symbol)}  觀察價：{price}  張數：{qty}\n此功能未連接券商帳戶，不代表實際下單。",
        quickReplies,
    )


def _replyWatchlistView(replyToken, user):
    conn = getConnection()
    try:
        rows = conn.execute(
            """SELECT w.symbol, w.created_at,
                      f.trading_date, f.close_price, f.ma20, f.ma60, f.rsi,
                      (
                          SELECT base.close_price
                          FROM stock_daily_features base
                          WHERE base.symbol = w.symbol
                            AND base.trading_date <= date(w.created_at)
                            AND base.close_price IS NOT NULL
                          ORDER BY base.trading_date DESC
                          LIMIT 1
                      ) AS added_close_price,
                      (
                          SELECT base.trading_date
                          FROM stock_daily_features base
                          WHERE base.symbol = w.symbol
                            AND base.trading_date <= date(w.created_at)
                            AND base.close_price IS NOT NULL
                          ORDER BY base.trading_date DESC
                          LIMIT 1
                      ) AS added_price_date
               FROM watchlists w
               LEFT JOIN stock_daily_features f
                 ON f.symbol = w.symbol
                 AND f.trading_date = (
                     SELECT MAX(trading_date) FROM stock_daily_features WHERE symbol = w.symbol
                 )
               WHERE w.user_id = ?
               ORDER BY w.created_at DESC
               LIMIT 20""",
            (user["id"],),
        ).fetchall()
    finally:
        conn.close()

    quickReplies = [
        makePostbackQuickReply("今日推薦", "task=reco_today", "今日推薦"),
        makePostbackQuickReply("手動追蹤", "task=portfolio_view", "手動追蹤"),
    ]
    if not rows:
        replyText(replyToken, "目前沒有最愛清單。\n可輸入「加入最愛 2330」或「加入最愛 台積電」", quickReplies)
        return

    rawItems = [dict(row) for row in rows]
    recoMap = _loadWatchlistRecommendationMap([item["symbol"] for item in rawItems])
    items = []
    for item in rawItems:
        item["stock_name"] = getStockName(item["symbol"])
        item.update(recoMap.get(item["symbol"], {}))
        _fillWatchlistTechnical(item)
        items.append(item)
    replyFlex(replyToken, "我的最愛", buildWatchlistCarousel(items), quickReplies)


def _fillWatchlistTechnical(item):
    if item.get("ma20") is not None and item.get("ma60") is not None and item.get("rsi") is not None:
        item["technical_source"] = "stock_daily_features"
        return
    technical = getRecentTechnicalSnapshot(item.get("symbol"))
    if not technical:
        item["technical_source"] = "missing"
        return
    for key in ("ma5", "ma20", "ma60", "rsi", "macd", "technical_days", "technical_source"):
        if technical.get(key) is not None:
            item[key] = technical[key]


def _loadWatchlistRecommendationMap(symbols):
    symbols = [symbol for symbol in symbols if symbol]
    recoDate = getLatestRecommendationDate()
    if not symbols or not recoDate:
        return {}
    placeholders = ",".join("?" for _ in symbols)
    conn = getConnection()
    try:
        rows = conn.execute(
            f"""SELECT symbol, trading_date AS recommendation_date, strategy_type, score_total
                FROM recommendation_snapshots
                WHERE trading_date = ?
                  AND symbol IN ({placeholders})
                ORDER BY score_total DESC""",
            (recoDate, *symbols),
        ).fetchall()
    finally:
        conn.close()

    result = {}
    for row in rows:
        item = dict(row)
        result.setdefault(item["symbol"], item)
    return result


def _handleWatchlistAdd(replyToken, user, route):
    raw = route.get("symbol") or route.get("extra", {}).get("symbol")
    groups = route.get("groups", ())
    if not raw and groups:
        raw = groups[-1]
    symbol = resolveStockSymbol(raw)
    if not symbol:
        replyText(replyToken, f"找不到「{raw}」對應的股票。")
        return

    conn = getConnection()
    try:
        count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM watchlists WHERE user_id = ?",
            (user["id"],),
        ).fetchone()["cnt"]
        if count >= 20:
            replyText(replyToken, "我的最愛上限為 20 檔，請先移除舊標的。")
            return
        conn.execute(
            "INSERT OR IGNORE INTO watchlists (user_id, symbol) VALUES (?, ?)",
            (user["id"], symbol),
        )
        conn.commit()
    finally:
        conn.close()

    replyText(
        replyToken,
        f"已加入最愛：{symbol} {getStockName(symbol)}",
        [makePostbackQuickReply("查看最愛", "task=watchlist_view", "我的最愛")],
    )


def _handleWatchlistRemove(replyToken, user, route):
    raw = route.get("symbol") or route.get("extra", {}).get("symbol")
    groups = route.get("groups", ())
    if not raw and groups:
        raw = groups[-1]
    symbol = resolveStockSymbol(raw)
    if not symbol:
        replyText(replyToken, f"找不到「{raw}」對應的股票。")
        return

    conn = getConnection()
    try:
        conn.execute(
            "DELETE FROM watchlists WHERE user_id = ? AND symbol = ?",
            (user["id"], symbol),
        )
        conn.commit()
    finally:
        conn.close()

    replyText(
        replyToken,
        f"已移除最愛：{symbol} {getStockName(symbol)}",
        [makePostbackQuickReply("查看最愛", "task=watchlist_view", "我的最愛")],
    )
