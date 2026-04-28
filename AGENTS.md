# Repository Guidelines

## Project Structure & Module Organization
`app/` contains the runtime code. Use `app/main.py` for the FastAPI entrypoint, `app/handlers/` for LINE event routing, `app/services/` for data, AI, and messaging logic, `app/templates/` for Flex message payload builders, `app/scheduler/` for APScheduler jobs, and `app/models/` for shared model code. Operational scripts live in `scripts/` (`init_db.py`, rich menu generation and deployment). Static assets belong in `assets/`, and the local SQLite file is stored under `data/`.

## Build, Test, and Development Commands
Create a local environment and install dependencies with `python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt`.
Initialize the database with `python scripts/init_db.py`.
Run the app locally with `python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --reload`.
Verify the service with `curl http://127.0.0.1:${PORT:-8000}/health`.
Build and run the container with `docker build -t twse-line-bot .` and `docker run --rm -p 8000:8000 ... twse-line-bot`.

## Coding Style & Naming Conventions
Follow the existing Python style: 4-space indentation, module files in `snake_case`, and function names matching the current codebase convention, which is often `camelCase` for service and handler functions. Keep imports grouped and avoid moving business logic into `app/main.py`; route orchestration belongs in handlers and reusable logic in services. Prefer small, explicit functions over deeply nested branching.

## Testing Guidelines
Use the existing `unittest` suite under `tests/`. For new work, add targeted tests under `tests/` with filenames like `test_line_service.py` or `test_daily_etl.py`. Focus first on service-layer behavior and scheduler-safe logic, then cover handlers/templates with targeted integration tests. Before opening a PR or declaring a feature complete, run `./.venv/bin/python -m unittest discover -s tests -q`, `./.venv/bin/python scripts/qa_user_flows.py`, and any affected script directly.

This project requires strict, user-flow-level QA. Do not stop at unit tests, service mocks, or template-only assertions when changing user-facing behavior. For LINE-facing work, also run `./.venv/bin/python scripts/qa_api_flows.py`, which exercises local FastAPI endpoints and simulates LINE button/postback handler flows without sending live LINE messages. The QA must inspect the actual returned Flex/Text payloads and verify the content a user would see, including dates, labels, quick replies, and missing-data explanations.

When a bug is reported from a real user path, reproduce it through the project API/handler path first, then fix, then rerun the same simulated path and show the before/after output or key returned text. Avoid relying on fake data unless the test is explicitly about an isolated edge case; prefer the local SQLite state and real handler orchestration. If fake data is necessary, say so and add a separate integration-style check against the real DB when possible.

When changing recommendation, AI context, backfill, or market-date logic, explicitly test these user paths:
- `今日推薦` should default to wave/swing recommendations, not mixed recommendations.
- `長投推薦` should remain available as a separate user action.
- Recommendation cards must include industry, factor breakdown, data quality, price plan, and structure reading.
- Detailed analysis must distinguish `price_source_date`, `market_fundamental_date`, and `recommendation.trading_date`.
- If a recommendation snapshot is stale relative to the latest single-stock price date, context must expose `recommendation.is_stale=true` and `current_signal`.
- Button/postback simulation for `task=reco_today` must validate the actual returned Flex payload contains `資料透明度`, `推薦基準`, and `價格資料`.
- If the latest feature date is newer than the latest complete market baseline but has too few symbols, the returned LINE payload must explain the partial-date baseline rather than silently showing stale-looking dates.
- ETL must not treat partial historical backfill rows as a complete market day; tests must cover the threshold behavior.

## LINE UX Guidelines
LINE is a messaging app, so avoid dumping long paragraphs into text bubbles. Prefer Flex Messages, carousel cards, compact rows, quick replies, and rich-menu/postback actions for user-facing flows. Keep text professional, concise, and scannable. Do not use emoji. Use short labels and visible data dates.

For UI/UX changes, verify:
- Important answers are chunked into cards or rows, not one large text block.
- Quick replies are relevant to the next likely action and stay within LINE's limit of 13 items.
- Postback actions use clear labels and `displayText` where helpful so users can see what they tapped.
- Flex cards expose source dates and missing-data states near the data they qualify.
- The first screen of a carousel should not hide critical caveats unless it is a deliberate baseline notice card.
- A user can complete common flows by tapping buttons, with typing required only for stock symbols, prices, quantities, or open-ended AI questions.

Use LINE MCP cautiously. Prefer local QA scripts first. Do not broadcast test messages. If a live LINE test is needed, only push to the configured destination user and mention that it consumes quota.

## Data & Research Rules
Treat `stock_daily_features` as a mixed table containing full-market daily rows plus per-symbol historical backfill rows. Never use raw `MAX(trading_date)` as the market baseline. Use `getLatestMarketFeatureDate()` or the same `MARKET_BASELINE_MIN_SYMBOLS` rule so partial backfill dates do not become recommendation or market-summary baselines.

Do not present model outputs as guaranteed predictions. Use "情境目標", "轉弱價", "當下估算", and "歷史/規則訊號" language unless a validated backtest proves stronger wording. Basic analysis should mention industry context when `industry_context` is available.

CMONEY/Qdata/DataHub/數據貓頭鷹 must be treated as licensed third-party data services. Do not assume any CMONEY endpoint is free, anonymous, or keyless. If integrating CMONEY, use an explicit adapter, document required credentials in `.env.example`, keep credentials out of source control, preserve TWSE/TPEx/FinMind fallback paths, and add user-flow QA that verifies source dates, entitlement failures, and missing-data messages.

MOPS material information is allowed as a free/no-key OSINT enrichment only through documented public web surfaces such as `mopsov.twse.com.tw`. Treat it as best-effort event context: cache responses, parse defensively, expose source/fetched dates, do not let failures block stock query or AI flows, and do not use announcement titles as deterministic price predictions.

## Commit & Pull Request Guidelines
This repository currently has no Git commit history, so use clear imperative commit messages such as `Add realtime quote fallback` or `Fix alert threshold parsing`. Keep commits scoped to one change. PRs should include a short problem statement, a summary of the approach, any required env vars or migration steps, and screenshots or LINE message captures when Flex output or rich menu assets change.

## Security & Configuration Tips
Keep secrets in `.env`; never commit `Channel_Secret`, `Channel_Access_Token`, or `OPENAI_API_KEY`. Use `.env.example` as the template for new variables. Treat `data/*.db` as local state, not source-controlled content.
