"""Backtest stored recommendation snapshots against forward returns.

This is intentionally simple and point-in-time: it only uses recommendation rows
already written for a signal date and prices observed after that date.
"""
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import getConnection


HORIZONS = (5, 20, 60)


def main():
    conn = getConnection()
    try:
        for strategy in ("swing", "long_term"):
            rows = conn.execute(
                """SELECT trading_date, symbol, score_total
                   FROM recommendation_snapshots
                   WHERE strategy_type = ?
                   ORDER BY trading_date, score_total DESC""",
                (strategy,),
            ).fetchall()
            print(f"\nstrategy={strategy} signals={len(rows)}")
            for horizon in HORIZONS:
                returns = [_forwardReturn(conn, row["symbol"], row["trading_date"], horizon) for row in rows]
                returns = [value for value in returns if value is not None]
                if not returns:
                    print(f"  {horizon}D: insufficient forward prices")
                    continue
                hitRate = sum(1 for value in returns if value > 0) / len(returns) * 100
                avgReturn = sum(returns) / len(returns)
                medianReturn = statistics.median(returns)
                worstReturn = min(returns)
                bestReturn = max(returns)
                print(
                    f"  {horizon}D: n={len(returns)} "
                    f"hit={hitRate:.1f}% avg={avgReturn:.2f}% median={medianReturn:.2f}% "
                    f"min={worstReturn:.2f}% max={bestReturn:.2f}%"
                )
    finally:
        conn.close()


def _forwardReturn(conn, symbol, signalDate, horizon):
    prices = conn.execute(
        """SELECT trading_date, close_price
           FROM stock_daily_features
           WHERE symbol = ? AND trading_date >= ? AND close_price IS NOT NULL
           ORDER BY trading_date ASC
           LIMIT ?""",
        (symbol, signalDate, horizon + 1),
    ).fetchall()
    if len(prices) <= horizon:
        return None
    start = prices[0]["close_price"]
    end = prices[horizon]["close_price"]
    if not start:
        return None
    return (end - start) / start * 100


if __name__ == "__main__":
    main()
