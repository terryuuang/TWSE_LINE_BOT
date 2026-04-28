# Architecture And Research Review

Date: 2026-04-27

## Executive Diagnosis

The current system is a useful LINE research assistant, but it is not yet a validated prediction engine. Its strongest parts are deterministic data grounding, clear user flows, and explainable rule scoring. Its weakest parts are historical data depth, model validation, factor attribution, and portfolio-level risk controls.

The most important technical finding is that the local database currently has only 9 trading dates. As a result, most medium-horizon indicators in `stock_daily_features` are empty:

| Field | Filled / Total |
| --- | ---: |
| `ma5` | 20534 / 20612 |
| `ma20` | 0 / 20612 |
| `ma60` | 0 / 20612 |
| `rsi` | 0 / 20612 |
| `macd` | 0 / 20612 |
| `roe` | 1824 / 20612 |
| `operating_cash_flow` | 6 / 20612 |

This means the current recommender often ranks with partial information. Long-term scoring is mostly quality/value/fundamental data; swing scoring cannot reliably use medium-term momentum until historical OHLCV is backfilled.

## Institutional Research Principles To Adopt

Institutional factor frameworks generally separate stock selection into measurable return drivers rather than relying on a single composite score. Sources reviewed:

| Source | Relevant idea for this project |
| --- | --- |
| AQR, Understanding Factor Investing | Use quantifiable traits such as value, momentum, quality, low volatility, and multi-factor diversification rather than discretionary single-stock stories. |
| BlackRock, What is Factor Investing | Separate macro factors from style factors; recognize that factors can underperform in specific regimes. |
| J.P. Morgan Private Bank, factor investing | Blend growth, value, and quality because factor leadership changes across market cycles. |
| CFA Institute, Backtesting & Simulation | Use rolling-window or walk-forward backtesting; explicitly check look-ahead bias, survivorship bias, fat tails, and regime changes. |
| Man Group, Overfitting and Its Impact on the Investor | Avoid testing many parameter variations until noise looks like alpha; keep models explainable and penalize complexity. |

Links:

- https://funds.aqr.com/Insights/Strategies/Understanding-Factor-Investing
- https://www.blackrock.com/us/individual/investment-ideas/what-is-factor-investing
- https://privatebank.jpmorgan.com/nam/en/insights/markets-and-investing/how-is-factor-investing-key-to-a-stable-investment-portfolio
- https://www.cfainstitute.org/insights/professional-learning/refresher-readings/2026/backtesting-and-simulation
- https://www.man.com/insights/overfitting-and-its-impact-on-the-investor

## Current Architecture Assessment

### What Is Sound

| Area | Assessment |
| --- | --- |
| LINE routing | `handlers/` and `task_router.py` keep user flows separated from services. This is good enough for current scope. |
| AI grounding | `ai_context_service.py` and tool outputs constrain the LLM to provided data, reducing hallucinated market claims. |
| Data retention | `cleanupOldData()` prevents unlimited SQLite growth. |
| Explainability | `recommendation_snapshots` stores score components and reasons, which is necessary for user trust. |
| Deterministic fallback | Most features continue working when optional FinMind cashflow is rate-limited. |

### Main Problems

| Severity | Problem | Why it matters |
| --- | --- | --- |
| High | Insufficient historical data | MA20, MA60, RSI, MACD are mostly unavailable, so scores do not reflect the intended framework. |
| High | No backtest harness | There is no way to know whether 75 vs 79 actually predicts next-week or next-month returns. |
| High | No prediction target definition | "Recommended" is not tied to a measurable target such as 5-day forward return, 20-day drawdown, or risk-adjusted excess return. |
| Medium | Score components are hand-tuned | Rules are explainable, but weights are not calibrated to historical outcomes. |
| Medium | No market regime layer | The system uses the same scoring logic in risk-on and risk-off markets. Institutional frameworks rotate factor emphasis by regime. |
| Medium | No transaction-cost model | A swing system must account for spread, tax, fees, and turnover. |
| Medium | SQLite is acceptable now but will constrain research | Production bot can remain SQLite short term, but research/backtesting should move to a columnar file or analytical DB. |
| Low | AI phrasing can imply confidence | The prompt should distinguish "screening signal" from "forecast" until validation exists. |

## Recommended Target Architecture

The project should evolve from "rule score plus AI explanation" into a four-layer research system:

| Layer | Responsibility | Example outputs |
| --- | --- | --- |
| Data lake | Store raw price, volume, fundamentals, events, and source timestamps | `raw_daily_prices`, `raw_financials`, `data_quality_report` |
| Feature engine | Compute point-in-time factors without look-ahead | momentum, quality, value, low-volatility, liquidity, event-risk |
| Research engine | Backtest ranking signals and calibrate weights | IC, hit rate, forward return deciles, max drawdown, turnover |
| Product layer | LINE cards, AI explanations, alerts | recommendation cards, detailed analysis, watchlist risk alerts |

## Factor Model Proposal

Replace a single opaque total score with factor families:

| Factor | Current fields | Needed additions |
| --- | --- | --- |
| Momentum | MA5, MA20, MA60, RSI, MACD | 20/60/120-day return, 52-week high distance, volume-adjusted breakout |
| Quality | ROE, ROA, margins, cashflow | earnings stability, accruals, leverage trend, cash conversion |
| Value | PE, PB, dividend yield | EV/EBITDA if available, sector-relative valuation, historical valuation percentile |
| Growth | revenue YoY, EPS | 3/6/12-month revenue trend, earnings revision proxy, margin expansion |
| Low risk | event flags, debt/current ratio | 60-day volatility, downside volatility, max drawdown, beta to market |
| Liquidity | volume | turnover value, liquidity percentile, slippage estimate |

The recommendation card should display both total score and factor profile. This prevents users from thinking two 78-point stocks are equivalent when one is quality-led and the other is momentum-led.

## Prediction Framing

Data can be analyzed and some patterns can be forecast probabilistically, but markets are adaptive. The right framing is:

| Avoid saying | Prefer saying |
| --- | --- |
| "Will rise" | "Historically this signal has had positive forward-return expectancy" |
| "Buy signal" | "Signal strength entered top decile under current rules" |
| "AI predicts" | "Model estimates probability / expected return range" |
| "Score 80 means safe" | "Score 80 means factor profile is strong, but drawdown risk remains" |

For the bot, every recommendation should eventually carry:

- signal date
- horizon: intraday, 5 trading days, 20 trading days, 60 trading days
- expected return bucket
- drawdown risk bucket
- confidence level based on data completeness and historical validation

## Implementation Roadmap

### Phase 1: Fix Data Foundation

- Add historical backfill for at least 260 trading days.
- Store raw daily prices separately from derived features.
- Add a daily data-quality report before scoring.
- Block or downgrade recommendations when required fields are missing.

### Phase 2: Add Research Validation

- Add `scripts/backtest_recommendations.py`.
- Test forward returns at 5D, 20D, and 60D.
- Report hit rate, average return, median return, max drawdown, turnover, and score decile performance.
- Add transaction-cost assumptions for swing strategies.

### Phase 3: Upgrade Factor Scoring

- Convert scores to factor percentiles within the Taiwan stock universe.
- Add sector-relative scoring for valuation and profitability.
- Add market-regime adjustment based on breadth, index trend, and volatility.
- Store factor scores in DB so AI can explain "why this stock ranked high."

### Phase 4: Prediction Layer

- Only after backtesting exists, train a simple baseline model such as logistic regression or gradient boosting.
- Target should be explicit, for example: probability of beating universe median return over 20 trading days.
- Validate with walk-forward testing, not random train/test split.
- Keep rule score as benchmark; the ML model must beat it out-of-sample before becoming user-facing.

## Immediate Engineering Priorities

1. Historical OHLCV backfill and indicator recomputation.
2. Data completeness gate before recommendation scoring.
3. Backtest script with point-in-time snapshots.
4. Factor-score schema and display.
5. AI prompt update to use validated-signal language instead of deterministic prediction language.

## Implementation Notes Added

The first implementation pass adds:

- Background historical OHLCV backfill in both development and production.
- A throttled startup backfill batch plus interval batches controlled by `HISTORICAL_BACKFILL_*` environment variables.
- A separate `backfill_state` table to track per-symbol progress and failures.
- A market-date guard so partial single-symbol backfill dates do not become the system's latest market baseline.
- Recommendation factor fields for momentum, quality, value, growth, low risk, liquidity, and data quality.
- A point-in-time backtest scaffold in `scripts/backtest_recommendations.py`.

## Bottom Line

The architecture is directionally correct for a research assistant, but not yet rigorous enough for prediction. The next major improvement should not be a more complex AI prompt. It should be a research loop: historical data, point-in-time features, walk-forward backtesting, cost-aware evaluation, then factor-calibrated scoring.
