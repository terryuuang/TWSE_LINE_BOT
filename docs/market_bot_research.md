# Market Bot Research Notes

## Free Data Stack

- TWSE/TPEx official endpoints: use for daily close, market breadth, PE/PB, listed/OTC event flags, and MOPS-style financial rows. These are the baseline because the source is official, but most data is end-of-day or filing-based.
- TWSE MIS / twstock realtime: use for intraday quote snapshots and market-open detection. Treat as best-effort, cache aggressively, and show update time because rate limits and temporary gaps are normal.
- FinMind: use as a supplemental source for cash-flow, historical, and broader datasets. It is useful for hobby and prototype workflows, but the app must surface rate-limit and freshness notices.
- yfinance/Yahoo wrappers: use only as a fallback or non-Taiwan supplement. The API is unofficial and can be blocked or change behavior.

## Bot UX Patterns Worth Copying

- Fast symbol lookup and command shortcuts: users should be able to type `查 2330` or tap a quick reply without learning command syntax.
- Visual chart first, explanation second: chat users scan images and price blocks faster than dense paragraphs.
- Transparent data freshness: every recommendation should show price date, recommendation date, report period, and source family.
- Watchlist and alerts: users return when the bot remembers what they care about and pushes only when a condition changes.
- Continuation memory: follow-up buttons must preserve the last stock, recommendation list, and strategy.
- Performance accountability: if the bot gives model recommendations, track later outcomes and show hit rate by strategy/regime before claiming quality.

## Institutional Logic To Apply Conservatively

- Start with regime: market breadth, trend, liquidity, and event risk decide whether a good stock is actionable now.
- Separate horizon: swing uses momentum, volume, support/weak price, and overheating; long-term uses quality, growth, valuation, balance sheet, and cash flow.
- Require risk/reward: never present a stock without scenario target, weak price, and the factor that would invalidate the thesis.
- Prefer factor confluence over one metric: combine momentum, quality, value, growth, low risk, and liquidity; expose the factor breakdown so users can disagree intelligently.
- Use point-in-time discipline: recommendations should only use data available at the recommendation date; newer partial backfill can inform current signal but must not rewrite old rankings.

## Current Product Pain Points Found

- Recommendation cards previously did not make data freshness obvious enough. Fixed by adding a data transparency block.
- Stock cards showed price and metrics, but users could still confuse price date, report period, and recommendation date. Fixed by adding a data transparency block.
- The continuation quick reply was ambiguous because it sent only literal text. Fixed by turning it into a session-aware continuation prompt.
- Market baseline logic had repeated hard-coded `1000` thresholds. Fixed by centralizing latest recommendation date selection behind the same market baseline rule.

