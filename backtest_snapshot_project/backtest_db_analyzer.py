"""
analyze_backtest_results.py
────────────────────────────
Standalone reporting script for backtest_results.db.

Reads the signals + outcomes tables and prints:
  1. Database summary
  2. Signal type + horizon performance
  3. Bullish vs bearish performance
  4. Strength bucket performance
  5. Sector leaderboard
  6. Industry leaderboard
  7. Ticker leaderboard
  8. Worst-performing groups

Main metric:
  signed_edge_pct

For BULLISH signals:
    signed_edge_pct = price_return_pct

For BEARISH signals:
    signed_edge_pct = -price_return_pct

So:
  Bullish signal + stock goes up = positive edge
  Bearish signal + stock goes down = positive edge
"""

import sqlite3
from pathlib import Path
import numpy as np
import pandas as pd


# ── CONFIG ───────────────────────────────────────────────────────────────────

DB_PATH = Path(__file__).parent / "backtest_results.db"

MIN_N_DEFAULT = 100
MIN_N_TICKERS = 25
MIN_N_SECTORS = 100
MIN_N_INDUSTRIES = 50

VALID_HORIZONS = ["1d", "3d", "5d", "10d", "30d", "at_expiry"]


# ── HELPERS ──────────────────────────────────────────────────────────────────

def connect_db() -> sqlite3.Connection:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Could not find database: {DB_PATH}")

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def read_df(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> pd.DataFrame:
    return pd.read_sql_query(sql, conn, params=params)


def print_header(title: str) -> None:
    sep = "=" * 100
    print("\n" + sep)
    print(title)
    print(sep)


def print_subheader(title: str) -> None:
    print("\n" + "-" * 100)
    print(title)
    print("-" * 100)


def print_df(df: pd.DataFrame, max_rows: int = 25) -> None:
    if df.empty:
        print("No rows returned.")
        return

    with pd.option_context(
        "display.max_rows", max_rows,
        "display.max_columns", None,
        "display.width", 180,
        "display.float_format", "{:,.2f}".format,
    ):
        print(df.head(max_rows).to_string(index=False))


def base_join_sql() -> str:
    """
    Shared joined dataset.

    signed_edge_pct:
      BULLISH = normal return
      BEARISH = inverse return
    """
    return """
        FROM outcomes o
        JOIN signals s ON s.id = o.signal_id
        WHERE o.direction_correct IS NOT NULL
          AND o.price_return_pct IS NOT NULL
          AND s.signal_direction IN ('BULLISH', 'BEARISH')
    """

def load_joined_outcomes(conn: sqlite3.Connection) -> pd.DataFrame:
    """
    Load resolved signal + outcome rows into pandas.

    Adds:
      signed_edge_pct
      abs_return_pct
    """
    sql = f"""
        SELECT
            s.id AS signal_id,
            s.snapshot_filename,
            s.signal_date,
            s.ticker,
            s.sector,
            s.industry,
            s.signal_type,
            s.signal_direction,
            s.signal_strength,
            s.days_to_expiry,
            s.strike_distance_pct,
            s.oi_concentration_ratio,
            s.total_premium,
            o.horizon,
            o.price_return_pct,
            o.direction_correct
        {base_join_sql()}
    """

    df = read_df(conn, sql)

    if df.empty:
        return df

    df["signed_edge_pct"] = df.apply(
        lambda r: r["price_return_pct"]
        if r["signal_direction"] == "BULLISH"
        else -r["price_return_pct"],
        axis=1,
    )

    df["abs_return_pct"] = df["price_return_pct"].abs()

    return df


def sample_label(n: int) -> str:
    """
    Label result quality based on sample size.
    Tune these thresholds later as your dataset grows.
    """
    if n >= 1000:
        return "Reliable"
    if n >= 100:
        return "Developing"
    return "Too Small"


def add_quality_columns(df: pd.DataFrame) -> pd.DataFrame:
    """
    Adds:
      edge_quality_score
      sample_label

    edge_quality_score is not a trading signal.
    It is just a ranking helper for analysis/dashboard tables.
    """
    if df.empty:
        return df

    df = df.copy()

    # Prevent divide-by-zero or weird behavior around 0 sample rows.
    df["n"] = pd.to_numeric(df["n"], errors="coerce").fillna(0)

    # Accuracy boost/debuff around 50%.
    # Example:
    # 55% accuracy = 1.10 multiplier
    # 45% accuracy = 0.90 multiplier
    df["accuracy_multiplier"] = df["accuracy_pct"] / 50.0

    # Larger sample sizes should be rewarded, but not linearly.
    df["sample_weight"] = df["n"].apply(lambda x: np.log10(x) if x > 0 else 0)

    df["edge_quality_score"] = (
        df["avg_signed_edge_pct"]
        * df["sample_weight"]
        * df["accuracy_multiplier"]
    ).round(4)

    df["sample_label"] = df["n"].apply(lambda x: sample_label(int(x)))

    return df
# ── REPORTS ──────────────────────────────────────────────────────────────────

def database_summary(conn: sqlite3.Connection) -> None:
    print_header("BACKTEST DATABASE SUMMARY")

    summary = {
        "signals": conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0],
        "outcomes": conn.execute("SELECT COUNT(*) FROM outcomes").fetchone()[0],
        "resolved_outcomes": conn.execute(
            "SELECT COUNT(*) FROM outcomes WHERE direction_correct IS NOT NULL"
        ).fetchone()[0],
        "snapshots_processed": conn.execute(
            "SELECT COUNT(*) FROM processed_snapshots"
        ).fetchone()[0],
        "missing_ohlcv_tickers": conn.execute(
            "SELECT COUNT(*) FROM missing_ohlcv_log"
        ).fetchone()[0],
        "unique_tickers": conn.execute(
            "SELECT COUNT(DISTINCT ticker) FROM signals"
        ).fetchone()[0],
        "unique_sectors": conn.execute(
            "SELECT COUNT(DISTINCT sector) FROM signals WHERE sector IS NOT NULL"
        ).fetchone()[0],
        "unique_industries": conn.execute(
            "SELECT COUNT(DISTINCT industry) FROM signals WHERE industry IS NOT NULL"
        ).fetchone()[0],
    }

    date_range = conn.execute(
        "SELECT MIN(signal_date), MAX(signal_date) FROM signals"
    ).fetchone()

    expiry_check = conn.execute(
        """
        SELECT
            COUNT(*) AS at_expiry_rows,
            SUM(CASE WHEN expiration_date > DATE('now') THEN 1 ELSE 0 END) AS future_expiry_rows
        FROM outcomes o
        JOIN signals s ON s.id = o.signal_id
        WHERE o.horizon = 'at_expiry'
        """
    ).fetchone()

    for key, value in summary.items():
        print(f"{key:<25}: {value:,}")

    print(f"{'signal_date_range':<25}: {date_range[0]} → {date_range[1]}")
    print(f"{'at_expiry_rows':<25}: {expiry_check['at_expiry_rows']:,}")
    print(f"{'future_expiry_rows':<25}: {expiry_check['future_expiry_rows']:,}")


def horizon_counts(conn: sqlite3.Connection) -> None:
    print_subheader("Outcome Counts by Horizon")

    df = read_df(
        conn,
        """
        SELECT
            horizon,
            COUNT(*) AS outcome_rows,
            SUM(CASE WHEN direction_correct IS NOT NULL THEN 1 ELSE 0 END) AS resolved_rows
        FROM outcomes
        GROUP BY horizon
        ORDER BY
            CASE horizon
                WHEN '1d' THEN 1
                WHEN '3d' THEN 2
                WHEN '5d' THEN 3
                WHEN '10d' THEN 4
                WHEN '30d' THEN 5
                WHEN 'at_expiry' THEN 6
                ELSE 99
            END
        """
    )

    print_df(df)


def performance_by_signal_type(conn: sqlite3.Connection) -> None:
    print_subheader("Performance by Signal Type + Horizon")

    df = load_joined_outcomes(conn)

    if df.empty:
        print("No resolved outcome rows found.")
        return

    grouped = (
        df.groupby(["signal_type", "horizon"], dropna=False)
        .agg(
            n=("signal_id", "count"),
            accuracy_pct=("direction_correct", lambda x: round(x.mean() * 100, 2)),
            avg_raw_return_pct=("price_return_pct", "mean"),
            avg_signed_edge_pct=("signed_edge_pct", "mean"),
            median_signed_edge_pct=("signed_edge_pct", "median"),
            avg_abs_return_pct=("abs_return_pct", "mean"),
            worst_raw_return_pct=("price_return_pct", "min"),
            best_raw_return_pct=("price_return_pct", "max"),
        )
        .reset_index()
    )

    grouped = grouped[grouped["n"] >= MIN_N_DEFAULT]

    for col in [
        "avg_raw_return_pct",
        "avg_signed_edge_pct",
        "median_signed_edge_pct",
        "avg_abs_return_pct",
        "worst_raw_return_pct",
        "best_raw_return_pct",
    ]:
        grouped[col] = grouped[col].round(4)

    grouped = add_quality_columns(grouped)

    horizon_order = {
        "1d": 1,
        "3d": 2,
        "5d": 3,
        "10d": 4,
        "30d": 5,
        "at_expiry": 6,
    }

    grouped["horizon_sort"] = grouped["horizon"].map(horizon_order).fillna(99)

    grouped = grouped.sort_values(
        ["signal_type", "horizon_sort"]
    ).drop(columns=["horizon_sort", "accuracy_multiplier", "sample_weight"])

    print_df(grouped, max_rows=50)


def performance_by_direction(conn: sqlite3.Connection) -> None:
    print_subheader("Bullish vs Bearish Performance")

    df = load_joined_outcomes(conn)

    if df.empty:
        print("No resolved outcome rows found.")
        return

    grouped = (
        df.groupby(["signal_type", "signal_direction", "horizon"], dropna=False)
        .agg(
            n=("signal_id", "count"),
            accuracy_pct=("direction_correct", lambda x: round(x.mean() * 100, 2)),
            avg_raw_return_pct=("price_return_pct", "mean"),
            avg_signed_edge_pct=("signed_edge_pct", "mean"),
            median_signed_edge_pct=("signed_edge_pct", "median"),
            avg_abs_return_pct=("abs_return_pct", "mean"),
        )
        .reset_index()
    )

    grouped = grouped[grouped["n"] >= MIN_N_DEFAULT]

    for col in [
        "avg_raw_return_pct",
        "avg_signed_edge_pct",
        "median_signed_edge_pct",
        "avg_abs_return_pct",
    ]:
        grouped[col] = grouped[col].round(4)

    grouped = add_quality_columns(grouped)

    grouped = grouped.sort_values(
        "edge_quality_score",
        ascending=False,
    ).drop(columns=["accuracy_multiplier", "sample_weight"])

    print_df(grouped, max_rows=75)


def performance_by_strength_bucket(conn: sqlite3.Connection) -> None:
    print_subheader("Performance by Signal Strength Bucket")

    df = load_joined_outcomes(conn)

    if df.empty:
        print("No resolved outcome rows found.")
        return

    df["strength_bucket"] = pd.cut(
        df["signal_strength"],
        bins=[-0.01, 0.20, 0.40, 0.60, 0.80, 1.00],
        labels=[
            "0.00-0.20",
            "0.20-0.40",
            "0.40-0.60",
            "0.60-0.80",
            "0.80-1.00",
        ],
    )

    grouped = (
        df.groupby(["signal_type", "horizon", "strength_bucket"], dropna=False, observed=False)
        .agg(
            n=("signal_id", "count"),
            avg_strength=("signal_strength", "mean"),
            accuracy_pct=("direction_correct", lambda x: round(x.mean() * 100, 2)),
            avg_signed_edge_pct=("signed_edge_pct", "mean"),
            median_signed_edge_pct=("signed_edge_pct", "median"),
            avg_abs_return_pct=("abs_return_pct", "mean"),
        )
        .reset_index()
    )

    grouped = grouped[grouped["n"] >= MIN_N_DEFAULT]

    for col in [
        "avg_strength",
        "avg_signed_edge_pct",
        "median_signed_edge_pct",
        "avg_abs_return_pct",
    ]:
        grouped[col] = grouped[col].round(4)

    grouped = add_quality_columns(grouped)

    horizon_order = {
        "1d": 1,
        "3d": 2,
        "5d": 3,
        "10d": 4,
        "30d": 5,
        "at_expiry": 6,
    }

    grouped["horizon_sort"] = grouped["horizon"].map(horizon_order).fillna(99)

    grouped = grouped.sort_values(
        ["signal_type", "horizon_sort", "strength_bucket"]
    ).drop(columns=["horizon_sort", "accuracy_multiplier", "sample_weight"])

    print_df(grouped, max_rows=150)


def sector_leaderboard(conn: sqlite3.Connection) -> None:
    print_subheader("Top Sector Leaderboard")

    df = load_joined_outcomes(conn)

    if df.empty:
        print("No resolved outcome rows found.")
        return

    df = df[df["sector"].notna()]

    grouped = (
        df.groupby(["sector", "signal_type", "horizon"], dropna=False)
        .agg(
            n=("signal_id", "count"),
            accuracy_pct=("direction_correct", lambda x: round(x.mean() * 100, 2)),
            avg_signed_edge_pct=("signed_edge_pct", "mean"),
            median_signed_edge_pct=("signed_edge_pct", "median"),
            avg_abs_return_pct=("abs_return_pct", "mean"),
            avg_raw_return_pct=("price_return_pct", "mean"),
        )
        .reset_index()
    )

    grouped = grouped[grouped["n"] >= MIN_N_SECTORS]

    for col in [
        "avg_signed_edge_pct",
        "median_signed_edge_pct",
        "avg_abs_return_pct",
        "avg_raw_return_pct",
    ]:
        grouped[col] = grouped[col].round(4)

    grouped = add_quality_columns(grouped)

    grouped = grouped.sort_values(
        "edge_quality_score",
        ascending=False,
    ).drop(columns=["accuracy_multiplier", "sample_weight"])

    print_df(grouped, max_rows=40)


def industry_leaderboard(conn: sqlite3.Connection) -> None:
    print_subheader("Top Industry Leaderboard")

    df = load_joined_outcomes(conn)

    if df.empty:
        print("No resolved outcome rows found.")
        return

    df = df[df["industry"].notna()]

    grouped = (
        df.groupby(["sector", "industry", "signal_type", "horizon"], dropna=False)
        .agg(
            n=("signal_id", "count"),
            accuracy_pct=("direction_correct", lambda x: round(x.mean() * 100, 2)),
            avg_signed_edge_pct=("signed_edge_pct", "mean"),
            median_signed_edge_pct=("signed_edge_pct", "median"),
            avg_abs_return_pct=("abs_return_pct", "mean"),
            avg_raw_return_pct=("price_return_pct", "mean"),
        )
        .reset_index()
    )

    grouped = grouped[grouped["n"] >= MIN_N_INDUSTRIES]

    for col in [
        "avg_signed_edge_pct",
        "median_signed_edge_pct",
        "avg_abs_return_pct",
        "avg_raw_return_pct",
    ]:
        grouped[col] = grouped[col].round(4)

    grouped = add_quality_columns(grouped)

    grouped = grouped.sort_values(
        "edge_quality_score",
        ascending=False,
    ).drop(columns=["accuracy_multiplier", "sample_weight"])

    print_df(grouped, max_rows=50)


def ticker_leaderboard(conn: sqlite3.Connection) -> None:
    print_subheader("Top Ticker Leaderboard")

    df = load_joined_outcomes(conn)

    if df.empty:
        print("No resolved outcome rows found.")
        return

    grouped = (
        df.groupby(["ticker", "sector", "industry", "signal_type", "horizon"], dropna=False)
        .agg(
            n=("signal_id", "count"),
            unique_signal_dates=("signal_date", "nunique"),
            accuracy_pct=("direction_correct", lambda x: round(x.mean() * 100, 2)),
            avg_signed_edge_pct=("signed_edge_pct", "mean"),
            median_signed_edge_pct=("signed_edge_pct", "median"),
            avg_abs_return_pct=("abs_return_pct", "mean"),
            avg_raw_return_pct=("price_return_pct", "mean"),
        )
        .reset_index()
    )

    grouped = grouped[
        (grouped["n"] >= MIN_N_TICKERS)
        & (grouped["unique_signal_dates"] >= 2)
    ]

    for col in [
        "avg_signed_edge_pct",
        "median_signed_edge_pct",
        "avg_abs_return_pct",
        "avg_raw_return_pct",
    ]:
        grouped[col] = grouped[col].round(4)

    grouped = add_quality_columns(grouped)

    grouped = grouped.sort_values(
        "edge_quality_score",
        ascending=False,
    ).drop(columns=["accuracy_multiplier", "sample_weight"])

    print_df(grouped, max_rows=50)


def worst_groups(conn: sqlite3.Connection) -> None:
    print_subheader("Worst Signal Groups")

    df = load_joined_outcomes(conn)

    if df.empty:
        print("No resolved outcome rows found.")
        return

    grouped = (
        df.groupby(["signal_type", "signal_direction", "horizon"], dropna=False)
        .agg(
            n=("signal_id", "count"),
            accuracy_pct=("direction_correct", lambda x: round(x.mean() * 100, 2)),
            avg_signed_edge_pct=("signed_edge_pct", "mean"),
            median_signed_edge_pct=("signed_edge_pct", "median"),
            avg_abs_return_pct=("abs_return_pct", "mean"),
            avg_raw_return_pct=("price_return_pct", "mean"),
        )
        .reset_index()
    )

    grouped = grouped[grouped["n"] >= MIN_N_DEFAULT]

    for col in [
        "avg_signed_edge_pct",
        "median_signed_edge_pct",
        "avg_abs_return_pct",
        "avg_raw_return_pct",
    ]:
        grouped[col] = grouped[col].round(4)

    grouped = add_quality_columns(grouped)

    grouped = grouped.sort_values(
        "edge_quality_score",
        ascending=True,
    ).drop(columns=["accuracy_multiplier", "sample_weight"])

    print_df(grouped, max_rows=40)


def unusual_flow_sector_focus(conn: sqlite3.Connection) -> None:
    print_subheader("Unusual Flow: Sector Performance")

    df = load_joined_outcomes(conn)

    if df.empty:
        print("No resolved outcome rows found.")
        return

    df = df[
        (df["signal_type"] == "UNUSUAL_FLOW")
        & (df["sector"].notna())
    ]

    grouped = (
        df.groupby(["sector", "signal_direction", "horizon"], dropna=False)
        .agg(
            n=("signal_id", "count"),
            accuracy_pct=("direction_correct", lambda x: round(x.mean() * 100, 2)),
            avg_signed_edge_pct=("signed_edge_pct", "mean"),
            median_signed_edge_pct=("signed_edge_pct", "median"),
            avg_abs_return_pct=("abs_return_pct", "mean"),
            avg_raw_return_pct=("price_return_pct", "mean"),
        )
        .reset_index()
    )

    grouped = grouped[grouped["n"] >= 25]

    for col in [
        "avg_signed_edge_pct",
        "median_signed_edge_pct",
        "avg_abs_return_pct",
        "avg_raw_return_pct",
    ]:
        grouped[col] = grouped[col].round(4)

    grouped = add_quality_columns(grouped)

    grouped = grouped.sort_values(
        "edge_quality_score",
        ascending=False,
    ).drop(columns=["accuracy_multiplier", "sample_weight"])

    print_df(grouped, max_rows=50)


def export_core_csvs(conn: sqlite3.Connection) -> None:
    """
    Optional: exports the same core report tables to /reports_backtest_analysis.
    Useful later when comparing runs.
    """
    out_dir = Path(__file__).parent / "reports_backtest_analysis"
    out_dir.mkdir(exist_ok=True)

    exports = {
        "performance_by_signal_type.csv": f"""
            SELECT
                s.signal_type,
                o.horizon,
                COUNT(*) AS n,
                ROUND(AVG(o.direction_correct) * 100, 2) AS accuracy_pct,
                ROUND(AVG(o.price_return_pct), 4) AS avg_raw_return_pct,
                ROUND(AVG(
                    CASE
                        WHEN s.signal_direction = 'BULLISH' THEN o.price_return_pct
                        WHEN s.signal_direction = 'BEARISH' THEN -o.price_return_pct
                    END
                ), 4) AS avg_signed_edge_pct
            {base_join_sql()}
            GROUP BY s.signal_type, o.horizon
            ORDER BY s.signal_type, o.horizon
        """,

        "performance_by_direction.csv": f"""
            SELECT
                s.signal_type,
                s.signal_direction,
                o.horizon,
                COUNT(*) AS n,
                ROUND(AVG(o.direction_correct) * 100, 2) AS accuracy_pct,
                ROUND(AVG(o.price_return_pct), 4) AS avg_raw_return_pct,
                ROUND(AVG(
                    CASE
                        WHEN s.signal_direction = 'BULLISH' THEN o.price_return_pct
                        WHEN s.signal_direction = 'BEARISH' THEN -o.price_return_pct
                    END
                ), 4) AS avg_signed_edge_pct
            {base_join_sql()}
            GROUP BY s.signal_type, s.signal_direction, o.horizon
            ORDER BY avg_signed_edge_pct DESC
        """,

        "ticker_leaderboard.csv": f"""
            SELECT
                s.ticker,
                s.sector,
                s.industry,
                s.signal_type,
                o.horizon,
                COUNT(*) AS n,
                COUNT(DISTINCT s.signal_date) AS unique_signal_dates,
                ROUND(AVG(o.direction_correct) * 100, 2) AS accuracy_pct,
                ROUND(AVG(
                    CASE
                        WHEN s.signal_direction = 'BULLISH' THEN o.price_return_pct
                        WHEN s.signal_direction = 'BEARISH' THEN -o.price_return_pct
                    END
                ), 4) AS avg_signed_edge_pct,
                ROUND(AVG(o.price_return_pct), 4) AS avg_raw_return_pct
            {base_join_sql()}
            GROUP BY s.ticker, s.sector, s.industry, s.signal_type, o.horizon
            HAVING n >= {MIN_N_TICKERS}
               AND unique_signal_dates >= 2
            ORDER BY avg_signed_edge_pct DESC
        """,
    }

    for filename, sql in exports.items():
        df = read_df(conn, sql)
        df.to_csv(out_dir / filename, index=False)

    print_subheader("CSV Exports")
    print(f"Exported report CSVs to: {out_dir}")


# ── MAIN ─────────────────────────────────────────────────────────────────────

def main() -> None:
    conn = connect_db()

    try:
        database_summary(conn)
        horizon_counts(conn)
        performance_by_signal_type(conn)
        performance_by_direction(conn)
        performance_by_strength_bucket(conn)
        sector_leaderboard(conn)
        industry_leaderboard(conn)
        ticker_leaderboard(conn)
        unusual_flow_sector_focus(conn)
        worst_groups(conn)

        export_core_csvs(conn)

    finally:
        conn.close()


if __name__ == "__main__":
    main()