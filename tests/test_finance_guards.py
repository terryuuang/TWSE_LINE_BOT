import os
import tempfile
import unittest
from datetime import date
from unittest.mock import patch

from app import database
from app.scheduler.daily_etl import runDailyETL
from app.services.ai_context_service import buildGroundedContext
from app.services.chat_service import buildContinuationPrompt, rememberRecommendationList, touchChatContext
from app.services.stock_service import (
    _parseMopsMaterialHtml,
    enrichCashFlowForSymbol,
    getRecentTechnicalSnapshot,
    runCashflowCoverageBatch,
    runTechnicalCoverageBatch,
)
from app.templates.flex_ai import buildAIAnswerFlex
from app.templates.flex_portfolio import buildWatchlistCarousel
from app.templates.flex_reco import buildRecoCarousel
from app.templates.flex_summary import buildDailySummary
from app.templates.flex_stock import buildStockOverview


class FinanceGuardsTestCase(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tempdir.name, "test.db")
        self.original_db_path = database.DATABASE_PATH
        database.DATABASE_PATH = self.db_path
        database.initDatabase()

    def tearDown(self):
        database.DATABASE_PATH = self.original_db_path
        self.tempdir.cleanup()

    def _conn(self):
        return database.getConnection()

    def test_enrich_cashflow_keeps_rate_limit_notice(self):
        conn = self._conn()
        try:
            conn.execute(
                """INSERT INTO stock_daily_features
                   (trading_date, symbol, close_price, volume)
                   VALUES ('2026-04-20', '2330', 900, 1000000)"""
            )
            conn.commit()
        finally:
            conn.close()

        rate_limited = {
            "missing_data": ["FinMind 現金流暫時超過速率限制(429)，請稍後再試"],
            "rate_limited": True,
        }
        with patch("app.services.stock_service.FINMIND_CASHFLOW_ENABLED", True), patch(
            "app.services.stock_service.fetchFinMindCashFlow",
            return_value=rate_limited,
        ):
            result = enrichCashFlowForSymbol("2330")

        self.assertEqual(result, rate_limited)

        conn = self._conn()
        try:
            row = conn.execute(
                """SELECT cash_flow_date, operating_cash_flow, free_cash_flow
                   FROM stock_daily_features
                   WHERE symbol = '2330'"""
            ).fetchone()
        finally:
            conn.close()
        self.assertIsNone(row["cash_flow_date"])
        self.assertIsNone(row["operating_cash_flow"])
        self.assertIsNone(row["free_cash_flow"])

    def test_cleanup_old_data_respects_retention(self):
        # Use SQLite's local clock, matching the cleanup predicates.
        conn = self._conn()
        try:
            conn.execute(
                """INSERT INTO users (line_user_id, nickname)
                   VALUES ('u-test', 'tester')"""
            )
            user_id = conn.execute(
                "SELECT id FROM users WHERE line_user_id = 'u-test'"
            ).fetchone()["id"]
            conn.execute(
                """INSERT INTO stock_daily_features
                   (trading_date, symbol, close_price, volume)
                   VALUES (date('now', 'localtime', '-401 days'), '1101', 40, 1000),
                          (date('now', 'localtime', '-399 days'), '2330', 900, 1000)"""
            )
            conn.execute(
                """INSERT INTO recommendation_snapshots
                   (trading_date, strategy_type, symbol, score_total)
                   VALUES (date('now', 'localtime', '-181 days'), 'swing', '1101', 50),
                          (date('now', 'localtime', '-179 days'), 'long_term', '2330', 80)"""
            )
            conn.execute(
                """INSERT INTO push_logs
                   (user_id, push_type, symbols_json, sent_at)
                   VALUES (?, 'daily', '[]', datetime('now', 'localtime', '-91 days')),
                          (?, 'daily', '[]', datetime('now', 'localtime', '-89 days'))""",
                (user_id, user_id),
            )
            conn.execute(
                """INSERT INTO ai_sessions
                   (user_id, updated_at)
                   VALUES (?, datetime('now', 'localtime', '-8 days')),
                          (?, datetime('now', 'localtime', '-6 days'))""",
                (user_id, user_id),
            )
            conn.execute(
                """INSERT INTO chat_sessions
                   (user_id, updated_at)
                   VALUES (?, datetime('now', 'localtime', '-31 days'))""",
                (user_id,),
            )
            old_session_id = conn.execute(
                "SELECT id FROM chat_sessions WHERE user_id = ?",
                (user_id,),
            ).fetchone()["id"]
            conn.execute(
                """INSERT INTO chat_messages
                   (session_id, role, content, created_at)
                   VALUES (?, 'user', 'old message', datetime('now', 'localtime', '-31 days'))""",
                (old_session_id,),
            )
            conn.commit()
        finally:
            conn.close()

        with patch("app.database.FEATURE_RETENTION_DAYS", 400), patch(
            "app.database.RECOMMENDATION_RETENTION_DAYS", 180
        ), patch("app.database.PUSH_LOG_RETENTION_DAYS", 90), patch(
            "app.database.AI_SESSION_RETENTION_DAYS", 7
        ), patch("app.database.CHAT_SESSION_RETENTION_DAYS", 30):
            deleted = database.cleanupOldData()

        self.assertEqual(deleted["stock_daily_features"], 1)
        self.assertEqual(deleted["recommendation_snapshots"], 1)
        self.assertEqual(deleted["push_logs"], 1)
        self.assertEqual(deleted["ai_sessions"], 1)
        self.assertEqual(deleted["chat_messages"], 1)
        self.assertEqual(deleted["chat_sessions"], 1)

        conn = self._conn()
        try:
            counts = {
                "stock_daily_features": conn.execute("SELECT COUNT(*) FROM stock_daily_features").fetchone()[0],
                "recommendation_snapshots": conn.execute("SELECT COUNT(*) FROM recommendation_snapshots").fetchone()[0],
                "push_logs": conn.execute("SELECT COUNT(*) FROM push_logs").fetchone()[0],
                "ai_sessions": conn.execute("SELECT COUNT(*) FROM ai_sessions").fetchone()[0],
                "chat_messages": conn.execute("SELECT COUNT(*) FROM chat_messages").fetchone()[0],
                "chat_sessions": conn.execute("SELECT COUNT(*) FROM chat_sessions").fetchone()[0],
            }
        finally:
            conn.close()

        self.assertEqual(counts["stock_daily_features"], 1)
        self.assertEqual(counts["recommendation_snapshots"], 1)
        self.assertEqual(counts["push_logs"], 1)
        self.assertEqual(counts["ai_sessions"], 1)
        self.assertEqual(counts["chat_messages"], 0)
        self.assertEqual(counts["chat_sessions"], 0)

    def test_stock_overview_renders_cashflow_notice(self):
        feature = {
            "close_price": 900,
            "volume": 1000000,
            "ma5": 890,
            "ma20": 860,
            "pe": 20,
            "pb": 5,
            "roe": 25,
            "roa": 15,
            "gross_margin": 50,
            "operating_margin": 40,
            "net_margin": 35,
            "current_ratio": 150,
            "debt_ratio": 30,
            "operating_cash_flow": None,
            "free_cash_flow": None,
            "book_value_per_share": 180,
            "report_period": "2025Q4",
            "cash_flow_date": None,
            "stock_type": "STOCK",
            "cashflow_summary": "現金流資料不足",
            "cashflow_notice": "FinMind 現金流暫時超過速率限制(429)，請稍後再試",
            "cashflow_rate_limited": True,
            "fundamental_flags": [],
            "event_flags_json": "[]",
            "event_notes_json": "[]",
        }
        bubble = buildStockOverview("2330", "台積電", feature, view="fundamental")
        texts = _extract_texts_from_node(bubble)
        self.assertIn("FinMind 限流中", texts)

    def test_mops_material_parser_extracts_recent_events(self):
        html = """
        <table class='hasBorder'>
          <tr class='tblHead'><th>公司代號</th><th>公司名稱</th><th>發言日期</th><th>發言時間</th><th>主旨</th><th>&nbsp;</th></tr>
          <tr class='even'>
            <td>&nbsp;2330</td><td>&nbsp;台積電</td><td>&nbsp;115/04/10</td><td>&nbsp;13:50:36</td>
            <td><pre><font size='3'>&nbsp;台積公司2026年3月營收報告</font></pre></td><td>詳細資料</td>
          </tr>
          <tr class='odd'>
            <td>&nbsp;1303</td><td>&nbsp;南亞</td><td>&nbsp;115/04/09</td><td>&nbsp;17:10:00</td>
            <td><pre><font size='3'>&nbsp;其他公司公告</font></pre></td><td>詳細資料</td>
          </tr>
        </table>
        """
        events = _parseMopsMaterialHtml(html, "2330")

        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["symbol"], "2330")
        self.assertEqual(events[0]["date"], "2026-04-10")
        self.assertEqual(events[0]["time"], "13:50:36")
        self.assertEqual(events[0]["title"], "台積公司2026年3月營收報告")

    def test_stock_overview_renders_mops_material_events(self):
        feature = {
            "close_price": 900,
            "volume": 1000000,
            "ma5": 890,
            "ma20": 860,
            "pe": 20,
            "pb": 5,
            "report_period": "2025Q4",
            "stock_type": "股票",
            "cashflow_summary": "現金流資料不足",
            "fundamental_flags": [],
            "event_flags_json": "[]",
            "event_notes_json": "[]",
            "material_events": [
                {
                    "date": "2026-04-10",
                    "time": "13:50:36",
                    "title": "台積公司2026年3月營收報告",
                    "category": "revenue",
                }
            ],
        }
        bubble = buildStockOverview("2330", "台積電", feature)
        texts = _extract_texts_from_node(bubble)

        self.assertIn("近期重大訊息", texts)
        self.assertIn("2026-04-10 13:50:36", texts)
        self.assertIn("台積公司2026年3月營收報告", texts)
        self.assertIn("來源：MOPS 公開資訊觀測站", texts)

    def test_reco_carousel_renders_cashflow_notice(self):
        reco = {
            "symbol": "2330",
            "stock_name": "台積電",
            "strategy_type": "long_term",
            "score_total": 88,
            "reasons_json": '["獲利品質穩定"]',
            "risk_flags_json": '["留意估值"]',
            "event_flags_json": "[]",
            "event_notes_json": "[]",
            "eps": 10,
            "pe": 20,
            "pb": 5,
            "roe": 25,
            "debt_ratio": 30,
            "dividend_yield": 2,
            "revenue_yoy": 15,
            "operating_margin": 40,
            "net_margin": 35,
            "operating_cash_flow": 1000000000,
            "free_cash_flow": 500000000,
            "report_period": "2025Q4",
            "cashflow_notice": "FinMind 現金流暫時超過速率限制(429)，請稍後再試",
            "cashflow_rate_limited": True,
        }
        carousel = buildRecoCarousel([reco], "long_term")
        texts = _extract_texts_from_node(carousel["contents"][0])
        self.assertIn("FinMind 限流中", texts)

    def test_reco_carousel_renders_score_breakdown(self):
        reco = {
            "symbol": "5515",
            "stock_name": "建國",
            "strategy_type": "long_term",
            "score_total": 78.4,
            "score_technical": 6,
            "score_fundamental": 74.4,
            "score_risk": -2,
            "reasons_json": '["EPS 4.48"]',
            "risk_flags_json": '["短線未必立即發動"]',
            "event_flags_json": "[]",
            "event_notes_json": "[]",
            "industry": "營建",
            "trading_date": "2026-04-20",
            "price_source_date": "2026-04-20",
            "close_price": 40,
            "ma20": 38,
            "ma60": 35,
            "rsi": 62,
            "macd": 1.2,
            "volume": 60000000,
        }
        carousel = buildRecoCarousel([reco], "long_term")
        texts = _extract_texts_from_node(carousel["contents"][0])
        self.assertIn("78.4", texts)
        self.assertIn("技術", texts)
        self.assertIn("基本", texts)
        self.assertIn("風險", texts)
        self.assertIn("74.4", texts)
        self.assertIn("價格計畫｜情境估算，非保證預測", texts)
        self.assertIn("結構判讀", texts)
        self.assertIn("資料透明度", texts)
        self.assertIn("推薦基準", texts)
        self.assertIn("價格資料", texts)
        self.assertIn("TWSE/TPEx/MOPS/FinMind", texts)

    def test_recent_technical_snapshot_uses_stored_history_for_ma60(self):
        conn = self._conn()
        try:
            for day in range(1, 61):
                conn.execute(
                    """INSERT INTO stock_daily_features
                       (trading_date, symbol, close_price, volume)
                       VALUES (?, '2330', ?, 1000000)""",
                    (f"2026-02-{day:02d}", float(day)),
                )
            conn.commit()
        finally:
            conn.close()

        with patch("app.services.stock_service.twstock.Stock") as stock_cls:
            snapshot = getRecentTechnicalSnapshot("2330")

        stock_cls.assert_not_called()
        self.assertEqual(snapshot["ma60"], 30.5)
        self.assertEqual(snapshot["technical_days"], 60)
        self.assertEqual(snapshot["technical_source"], "sqlite")

    def test_ai_context_merges_latest_price_with_market_fundamentals(self):
        conn = self._conn()
        try:
            for index in range(1000):
                symbol = "1303" if index == 0 else f"8{index:03d}"
                conn.execute(
                    """INSERT INTO stock_daily_features
                       (trading_date, symbol, close_price, volume, ma20, ma60, rsi, macd,
                        pe, pb, eps, roe, revenue_yoy, net_margin)
                       VALUES ('2026-04-20', ?, 85.7, 1000000, 80.24, 79.53, 58.39, 1.62,
                               150.35, 1.91, 0.57, 1.36, 18.05, 2.1)""",
                    (symbol,),
                )
            conn.execute(
                """INSERT INTO stock_daily_features
                   (trading_date, symbol, close_price, volume, ma20, ma60, rsi, macd,
                    operating_cash_flow, free_cash_flow)
                   VALUES ('2026-04-27', '1303', 87.8, 2000000, 83.31, 81.0, 56.7, 2.03,
                           8649366000, -2679968000)"""
            )
            conn.execute(
                """INSERT INTO recommendation_snapshots
                   (trading_date, strategy_type, symbol, score_total, reasons_json, risk_flags_json)
                   VALUES ('2026-04-20', 'swing', '1303', 76, '["舊快照"]', '[]')"""
            )
            conn.commit()
        finally:
            conn.close()

        user = {"id": 1}
        with patch("app.services.ai_context_service.enrichCashFlowForSymbol", return_value=None), patch(
            "app.services.ai_context_service.getRealtimeQuote",
            return_value={"price": 87.8, "volume": 2000000, "time": "2026-04-27 18:00:00"},
        ), patch(
            "app.services.ai_context_service.getRecentTechnicalSnapshot",
            return_value={"ma20": 83.31, "ma60": 81.0, "rsi": 56.7, "macd": 2.03, "technical_days": 90},
        ), patch(
            "app.services.ai_context_service.getRecentMaterialEvents",
            return_value={
                "source": "MOPS 重大訊息",
                "source_url": "https://mopsov.twse.com.tw/mops/web/t05st01",
                "fetched_at": "2026-04-28 14:00:00",
                "items": [{"date": "2026-04-10", "time": "13:50:36", "title": "南亞重大訊息", "category": "other"}],
                "missing_data": [],
            },
        ):
            context = buildGroundedContext(user, "請分析 1303", "1303")

        stock = context["stock"]
        feature = stock["daily_feature"]
        self.assertEqual(feature["price_source_date"], "2026-04-27")
        self.assertEqual(feature["market_fundamental_date"], "2026-04-20")
        self.assertEqual(feature["close_price"], 87.8)
        self.assertEqual(feature["pe"], 150.35)
        self.assertEqual(feature["roe"], 1.36)
        self.assertTrue(stock["recommendation"]["is_stale"])
        self.assertIn("current_signal", stock)
        self.assertEqual(stock["current_signal"]["basis"], "realtime_price")
        self.assertEqual(stock["material_events"]["items"][0]["title"], "南亞重大訊息")

    def test_stock_overview_renders_data_freshness(self):
        feature = {
            "trading_date": "2026-04-20",
            "price_source_date": "2026-04-27",
            "close_price": 87.8,
            "volume": 2000000,
            "ma5": 86,
            "ma20": 83.31,
            "rsi": 56.7,
            "stock_type": "股票",
            "report_period": "2025Q4",
            "cashflow_summary": "現金流資料不足",
            "fundamental_flags": [],
            "event_flags_json": "[]",
            "event_notes_json": "[]",
        }
        reco = {"trading_date": "2026-04-20", "score_total": 76, "reasons_json": '["舊快照"]'}
        bubble = buildStockOverview("1303", "南亞", feature, reco=reco)
        texts = _extract_texts_from_node(bubble)

        self.assertIn("資料透明度", texts)
        self.assertIn("價格資料", texts)
        self.assertIn("2026-04-27", texts)
        self.assertIn("推薦基準", texts)
        self.assertIn("TWSE/TPEx/MOPS/FinMind", texts)

    def test_latest_recommendation_date_ignores_partial_backfill(self):
        conn = self._conn()
        try:
            for index in range(1000):
                conn.execute(
                    """INSERT INTO stock_daily_features
                       (trading_date, symbol, close_price, volume)
                       VALUES ('2026-04-20', ?, 50, 1000000)""",
                    (f"8{index:03d}",),
                )
            conn.execute(
                """INSERT INTO stock_daily_features
                   (trading_date, symbol, close_price, volume)
                   VALUES ('2026-04-27', '1303', 87.8, 2000000)"""
            )
            conn.execute(
                """INSERT INTO recommendation_snapshots
                   (trading_date, strategy_type, symbol, score_total)
                   VALUES ('2026-04-20', 'swing', '2330', 82),
                          ('2026-04-27', 'swing', '1303', 95)"""
            )
            conn.commit()
        finally:
            conn.close()

        self.assertEqual(database.getLatestMarketFeatureDate(), "2026-04-20")
        self.assertEqual(database.getLatestRecommendationDate(), "2026-04-20")

    def test_continue_prompt_keeps_recent_recommendations_after_general_question(self):
        conn = self._conn()
        try:
            conn.execute(
                """INSERT INTO users (line_user_id, nickname)
                   VALUES ('u-chat', 'tester')"""
            )
            user_id = conn.execute(
                "SELECT id FROM users WHERE line_user_id = 'u-chat'"
            ).fetchone()["id"]
            conn.commit()
        finally:
            conn.close()

        rememberRecommendationList(
            user_id,
            "swing",
            [{"symbol": "2330"}, {"symbol": "1303"}, {"symbol": "2317"}],
        )
        touchChatContext(user_id, topicType="general", lastIntent="ai_chat", contextPatch=None)

        prompt = buildContinuationPrompt(user_id)

        self.assertIn("波段推薦", prompt)
        self.assertIn("2330,1303,2317", prompt)
        self.assertIn("目前聚焦標的是 2330", prompt)

    def test_daily_etl_refetches_when_existing_rows_are_partial_backfill(self):
        conn = self._conn()
        try:
            for index in range(10):
                conn.execute(
                    """INSERT INTO stock_daily_features
                       (trading_date, symbol, close_price, volume)
                       VALUES ('2026-04-27', ?, 50, 1000000)""",
                    (f"8{index:03d}",),
                )
            conn.commit()
        finally:
            conn.close()

        records = [
            {"symbol": "2330", "name": "台積電", "close_price": 900, "volume": 1000000},
            {"symbol": "1303", "name": "南亞", "close_price": 87.8, "volume": 2000000},
        ]
        with patch("app.scheduler.daily_etl.MARKET_BASELINE_MIN_SYMBOLS", 100), patch(
            "app.scheduler.daily_etl.findLatestTradingDate",
            return_value=date(2026, 4, 27),
        ), patch("app.scheduler.daily_etl.fetchTWSEDailyQuotes", return_value=records), patch(
            "app.scheduler.daily_etl.fetchTPExDailyQuotes",
            return_value=[],
        ), patch("app.scheduler.daily_etl.fetchTWSEPERatio", return_value={}), patch(
            "app.scheduler.daily_etl.fetchTPEXPERatio",
            return_value={},
        ), patch("app.scheduler.daily_etl.fetchRevenueYoY", return_value={}), patch(
            "app.scheduler.daily_etl.fetchFinancialMetrics",
            return_value={},
        ), patch("app.scheduler.daily_etl.fetchMarketEventFlags", return_value={}), patch(
            "app.scheduler.daily_etl.saveDailyFeatures"
        ) as save_mock, patch("app.scheduler.daily_etl.refreshDailyQuotes") as refresh_mock, patch(
            "app.scheduler.daily_etl.refreshFeatureEnhancements"
        ) as refresh_enhance_mock, patch("app.scheduler.daily_etl.updateTechnicalIndicators") as tech_mock, patch(
            "app.scheduler.daily_etl.runTechnicalCoverageBatch"
        ) as technical_coverage_mock, patch("app.scheduler.daily_etl.runCashflowCoverageBatch") as cashflow_coverage_mock:
            runDailyETL()

        save_mock.assert_called_once()
        refresh_mock.assert_not_called()
        refresh_enhance_mock.assert_not_called()
        tech_mock.assert_called_once_with("2026-04-27")
        technical_coverage_mock.assert_called_once_with("2026-04-27")
        cashflow_coverage_mock.assert_called_once_with("2026-04-27")

    def test_ai_answer_uses_scannable_flex_sections(self):
        reply = (
            "結論\n"
            "偏觀察，不適合無條件追價。\n\n"
            "依據\n"
            "價格站上 MA20，但推薦基準日與價格資料日要分開看。\n"
            "量能仍需確認。\n\n"
            "條件\n"
            "若跌破轉弱價，短線條件失效。"
        )
        flex = buildAIAnswerFlex(reply, "2330")
        texts = _extract_texts_from_node(flex)

        self.assertEqual(flex["type"], "bubble")
        self.assertIn("AI 分析", texts)
        self.assertIn("標的 2330", texts)
        self.assertIn("結論", texts)
        self.assertIn("依據", texts)
        self.assertIn("條件", texts)
        self.assertTrue(all(len(text) <= 120 for text in texts if text not in ("AI 分析", "標的 2330")))

    def test_watchlist_card_renders_price_date_and_remove_action(self):
        flex = buildWatchlistCarousel([
            {
                "symbol": "2330",
                "stock_name": "台積電",
                "trading_date": "2026-04-27",
                "created_at": "2026-04-20 10:00:00",
                "close_price": 900,
                "added_close_price": 850,
                "ma20": 880,
                "ma60": 850,
                "rsi": 62,
                "technical_source": "stock_daily_features",
                "recommendation_date": "2026-04-27",
                "strategy_type": "swing",
                "score_total": 79,
            }
        ])
        texts = _extract_texts_from_node(flex)
        actions = _extract_actions_from_node(flex)

        self.assertIn("價格日期", texts)
        self.assertIn("2026-04-27", texts)
        self.assertIn("加入日期", texts)
        self.assertIn("2026-04-20", texts)
        self.assertIn("加入後漲跌", texts)
        self.assertIn("+5.9%", texts)
        self.assertIn("技術來源", texts)
        self.assertIn("本地日資料", texts)
        self.assertIn("模型狀態", texts)
        self.assertIn("波段 79.0｜2026-04-27", texts)
        self.assertIn("情境目標", texts)
        self.assertIn("轉弱價", texts)
        self.assertIn("失效條件", texts)
        self.assertIn("價格站上中長均線", texts)
        self.assertIn("移除", [a.get("label") for a in actions])
        self.assertIn("task=watchlist_remove&symbol=2330", [a.get("data") for a in actions])

    def test_watchlist_card_explains_missing_technical_data(self):
        flex = buildWatchlistCarousel([
            {
                "symbol": "5515",
                "stock_name": "建國",
                "trading_date": "2026-04-27",
                "close_price": 40.15,
            }
        ])
        texts = _extract_texts_from_node(flex)

        self.assertIn("技術資料不足，先看價格日期", texts)
        self.assertIn("技術來源", texts)
        self.assertIn("缺資料", texts)
        self.assertIn("模型狀態", texts)
        self.assertIn("未進最新推薦", texts)

    def test_daily_summary_renders_strategy_performance(self):
        flex = buildDailySummary(summaryData={
            "market_trend": "偏多",
            "market_status": "盤後",
            "as_of": "2026-04-28 09:00",
            "latest_date": "2026-04-27",
            "breadth": {"avg_change_pct": 0.5, "up_count": 1000, "down_count": 700, "note": "收盤樣本"},
            "recommendations": [],
            "long_term": [],
            "strategy_performance": {
                "horizon_days": 5,
                "evaluated_date": "2026-04-20",
                "regime": {"label": "偏多", "avg_change_pct": 0.8, "up_down": "1200/600"},
                "strategies": {
                    "swing": {"n": 10, "hit_rate": 60, "avg_return": 2.35},
                    "long_term": {"n": 10, "hit_rate": 50, "avg_return": -0.5},
                },
            },
            "data_coverage": {
                "date": "2026-04-27",
                "total": 2055,
                "technical_pct": 95.0,
                "fundamental_pct": 88.0,
                "cashflow_pct": 12.0,
                "event_count": 3,
            },
        })
        texts = _extract_texts_from_node(flex)

        self.assertIn("資料覆蓋率", texts)
        self.assertIn("市場樣本", texts)
        self.assertIn("2055 檔", texts)
        self.assertIn("策略回測摘要", texts)
        self.assertIn("評估快照 2026-04-20｜5日後表現", texts)
        self.assertIn("市場分層 偏多 +0.80%｜漲跌 1200/600", texts)
        self.assertIn("命中 60.00%｜均報 +2.35%", texts)

    def test_technical_coverage_batch_targets_missing_high_volume_rows(self):
        conn = self._conn()
        try:
            conn.execute(
                """INSERT INTO stock_daily_features
                   (trading_date, symbol, close_price, volume)
                   VALUES ('2026-04-27', '2330', 900, 9000000),
                          ('2026-04-27', '1303', 80, 1000)"""
            )
            conn.commit()
        finally:
            conn.close()

        records = [{"trading_date": "2026-04-27", "symbol": "2330", "close_price": 900, "volume": 1}]
        with patch("app.services.stock_service.fetchHistoricalDailyRows", return_value=records) as fetch_mock, patch(
            "app.services.stock_service.saveBackfilledDailyPrices",
            return_value=1,
        ) as save_mock, patch("app.services.stock_service.updateTechnicalIndicatorsForSymbols") as update_mock, patch(
            "app.services.stock_service._hasTechnicalForDate",
            return_value=True,
        ):
            result = runTechnicalCoverageBatch("2026-04-27", limit=1)

        self.assertEqual(result["processed"], 1)
        self.assertEqual(result["updated"], 1)
        fetch_mock.assert_called_once_with("2330")
        save_mock.assert_called_once_with("2330", records)
        update_mock.assert_called_once_with(tradingDate="2026-04-27", symbols=["2330"])

    def test_cashflow_coverage_batch_stops_on_rate_limit(self):
        conn = self._conn()
        try:
            conn.execute(
                """INSERT INTO stock_daily_features
                   (trading_date, symbol, close_price, volume)
                   VALUES ('2026-04-27', '2330', 900, 9000000),
                          ('2026-04-27', '1303', 80, 8000000)"""
            )
            conn.commit()
        finally:
            conn.close()

        with patch(
            "app.services.stock_service.enrichCashFlowForSymbol",
            return_value={"missing_data": ["rate limited"], "rate_limited": True},
        ) as enrich_mock:
            result = runCashflowCoverageBatch("2026-04-27", limit=2)

        self.assertEqual(result["processed"], 1)
        self.assertTrue(result["rate_limited"])
        enrich_mock.assert_called_once_with("2330")


def _extract_texts_from_node(node):
    texts = []
    if isinstance(node, dict):
        if node.get("type") == "text" and node.get("text") is not None:
            texts.append(node["text"])
        for value in node.values():
            texts.extend(_extract_texts_from_node(value))
    elif isinstance(node, list):
        for item in node:
            texts.extend(_extract_texts_from_node(item))
    return texts


def _extract_actions_from_node(node):
    actions = []
    if isinstance(node, dict):
        if isinstance(node.get("action"), dict):
            actions.append(node["action"])
        for value in node.values():
            actions.extend(_extract_actions_from_node(value))
    elif isinstance(node, list):
        for item in node:
            actions.extend(_extract_actions_from_node(item))
    return actions


if __name__ == "__main__":
    unittest.main()
