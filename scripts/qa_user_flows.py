"""Local QA checks for LINE bot user flows.

The script avoids sending LINE messages. It renders the same data structures
handlers/templates use, then checks for user-facing information that must exist.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import getConnection, getLatestMarketFeatureDate
from app.handlers.reco_handler import _decorateRows
from app.services.ai_context_service import buildGroundedContext
from app.templates.flex_reco import buildRecoCarousel


def main():
    failures = []
    failures.extend(_checkRecommendations("swing"))
    failures.extend(_checkRecommendations("long_term"))
    failures.extend(_checkDetailedContext("1303"))

    if failures:
        print("QA FAILED")
        for failure in failures:
            print(f"- {failure}")
        raise SystemExit(1)

    print("QA OK")


def _checkRecommendations(strategy):
    failures = []
    latestDate = getLatestMarketFeatureDate()
    if not latestDate:
        return ["無最新完整市場日，無法測推薦"]

    conn = getConnection()
    try:
        rows = conn.execute(
            """SELECT * FROM recommendation_snapshots
               WHERE trading_date = ? AND strategy_type = ?
               ORDER BY score_total DESC
               LIMIT 5""",
            (latestDate, strategy),
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        return [f"{strategy} 無推薦資料"]

    items = _decorateRows(rows)
    flex = buildRecoCarousel(items, strategy)
    texts = _extractTexts(flex)
    required = (
        "價格計畫｜情境估算，非保證預測",
        "結構判讀",
        "情境目標",
        "轉弱/停損",
        "資料透明度",
        "推薦基準",
        "價格資料",
        "TWSE/TPEx/MOPS/FinMind",
    )
    for text in required:
        if text not in texts:
            failures.append(f"{strategy} 推薦卡缺少：{text}")
    if not any("｜" in text for text in texts):
        failures.append(f"{strategy} 推薦卡缺少股票名稱與產業")
    return failures


def _checkDetailedContext(symbol):
    context = buildGroundedContext({"id": 1}, f"請分析 {symbol}", symbol)
    stock = context.get("stock") or {}
    feature = stock.get("daily_feature") or {}
    signal = stock.get("current_signal") or {}
    failures = []
    if not feature.get("price_source_date"):
        failures.append(f"{symbol} 詳細分析缺少 price_source_date")
    if not feature.get("market_fundamental_date"):
        failures.append(f"{symbol} 詳細分析缺少 market_fundamental_date")
    if "swing" not in signal:
        failures.append(f"{symbol} 詳細分析缺少 current_signal.swing")
    if not stock.get("industry_context"):
        failures.append(f"{symbol} 詳細分析缺少 industry_context")
    recommendation = stock.get("recommendation") or {}
    if recommendation and "is_stale" not in recommendation:
        failures.append(f"{symbol} 推薦快照缺少 is_stale 標記")
    return failures


def _extractTexts(node):
    texts = []
    if isinstance(node, dict):
        if node.get("type") == "text" and node.get("text") is not None:
            texts.append(node["text"])
        for value in node.values():
            texts.extend(_extractTexts(value))
    elif isinstance(node, list):
        for item in node:
            texts.extend(_extractTexts(item))
    return texts


if __name__ == "__main__":
    main()
