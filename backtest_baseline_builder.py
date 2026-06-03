"""
build_backtest_baselines.py
───────────────────────────
Build reusable baseline performance tables from backtest_results.db.

Purpose:
  - Summarize raw signals + outcomes into reusable historical baselines.
  - Store those baselines inside backtest_results.db.
  - Prepare the project for a future daily prediction/scoring engine.

Creates/Rebuilds:
  baseline_performance

This table can later be used by:
  - backtest_dashboard.py
  - daily_predictor.py
  - model scoring logic
"""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd


# ── ROOT CONFIG ──────────────────────────────────────────────────────────────

DB_PATH = Path(__file__).parent / "backtest_results.db"

VALID_HORIZONS = ["1d", "3d", "5d", "10d", "30d", "at_expiry"]

# ── DTE bucketing ─────────────────────────────────────────────────────────────
# Grouping by DTE range ties the analysis to your core thesis:
# how fast does price move toward a dominant strike given how far away expiry is?
DTE_BUCKET_BINS   = [-1, 14, 30, 60, 90, 9999]
DTE_BUCKET_LABELS = ["0-14d", "15-30d", "31-60d", "61-90d", "91d+"]

SAMPLE_LABEL_THRESHOLDS = {
    "Reliable": 1000,
    "Developing": 100,
    "Too Small": 0,
}

# Keep small rows available for future research, but avoid storing ultra-noisy groups.
MIN_N_TO_STORE = 25

# Ticker-level baselines are naturally smaller, so keep them if they have at least this many rows.
MIN_N_TICKER_TO_STORE = 10

STRENGTH_BUCKETS = [-0.01, 0.20, 0.40, 0.60, 0.80, 1.00]
STRENGTH_BUCKET_LABELS = [
    "0.00-0.20",
    "0.20-0.40",
    "0.40-0.60",
    "0.60-0.80",
    "0.80-1.00",
]


BASELINE_COLUMNS = [
    "baseline_level",
    "ticker",
    "sector",
    "industry",
    "signal_type",
    "signal_direction",
    "horizon",
    "strength_bucket",
    "dte_bucket",               # NEW — DTE range grouping
    "bullish_type_count",       # NEW — confluence dimension
    "n",
    "unique_signal_dates",
    "unique_snapshots",
    "accuracy_pct",             # raw, for reference
    "laplace_accuracy_pct",     # NEW — shrunk toward 50% by sample size
    "avg_raw_return_pct",
    "avg_signed_edge_pct",
    "median_signed_edge_pct",
    "avg_abs_return_pct",
    "edge_quality_score",
    "sample_label",
    "updated_at",
]


# ── DB HELPERS ───────────────────────────────────────────────────────────────

def connect_db() -> sqlite3.Connection:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Could not find database: {DB_PATH}")

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def load_joined_outcomes(conn: sqlite3.Connection) -> pd.DataFrame:
    """
    Load resolved signal + outcome rows.

    Adds:
      signed_edge_pct       — directionally signed return (+ = signal was right)
      abs_return_pct
      strength_bucket       — signal_strength in 0.20-wide bins
      dte_bucket            — days_to_expiry range (0-14d, 15-30d, …)
      laplace_accuracy_pct  — per-row placeholder (aggregated in build_baseline)

    Also LEFT JOINs signal_confluence so confluence dimensions are available
    for grouping without a separate load.  Confluence columns will be NULL for
    any signal written before this feature was added.
    """
    sql = """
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
            o.direction_correct,
            -- Confluence context (NULL if signal pre-dates the confluence table)
            sc.bullish_type_count,
            sc.bearish_type_count,
            sc.total_type_count,
            sc.consensus_direction,
            sc.consensus_pct
        FROM outcomes o
        JOIN signals s ON s.id = o.signal_id
        LEFT JOIN signal_confluence sc
            ON  sc.snapshot_filename = s.snapshot_filename
            AND sc.ticker            = s.ticker
            AND sc.expiration_date   = s.expiration_date
        WHERE o.direction_correct IS NOT NULL
          AND o.price_return_pct  IS NOT NULL
          AND s.signal_direction  IN ('BULLISH', 'BEARISH')
    """

    df = pd.read_sql_query(sql, conn)

    if df.empty:
        return df

    df["signal_date"] = pd.to_datetime(df["signal_date"], errors="coerce")

    df["signed_edge_pct"] = np.where(
        df["signal_direction"] == "BULLISH",
        df["price_return_pct"],
        -df["price_return_pct"],
    )

    df["abs_return_pct"] = df["price_return_pct"].abs()

    df["strength_bucket"] = pd.cut(
        df["signal_strength"],
        bins=STRENGTH_BUCKETS,
        labels=STRENGTH_BUCKET_LABELS,
    )

    df["dte_bucket"] = pd.cut(
        df["days_to_expiry"].fillna(-1).astype(int),
        bins=DTE_BUCKET_BINS,
        labels=DTE_BUCKET_LABELS,
    )

    return df


# ── METRIC HELPERS ───────────────────────────────────────────────────────────

def sample_label(n: int) -> str:
    if n >= SAMPLE_LABEL_THRESHOLDS["Reliable"]:
        return "Reliable"
    if n >= SAMPLE_LABEL_THRESHOLDS["Developing"]:
        return "Developing"
    return "Too Small"


def add_quality_columns(df: pd.DataFrame) -> pd.DataFrame:
    """
    Add:
      edge_quality_score   — ranking helper (not a trading signal)
      sample_label         — Reliable / Developing / Too Small

    edge_quality_score uses laplace_accuracy_pct (Laplace-smoothed) rather than
    raw accuracy so small samples with 100% accuracy don't dominate the rankings.

    Laplace smoothing formula: (correct + 1) / (n + 2)
    Effect: 100% on n=20  → 95.2%  (pulled toward 50%)
            60%  on n=500 → 60.1%  (barely changed)
    """
    if df.empty:
        return df

    df = df.copy()
    df["n"] = pd.to_numeric(df["n"], errors="coerce").fillna(0)

    # laplace_accuracy_pct may already be in df from build_baseline;
    # fall back to computing it from accuracy_pct + n if not present
    if "laplace_accuracy_pct" not in df.columns:
        # Approximate: reverse-engineer correct count from accuracy_pct
        correct_approx = (df["accuracy_pct"] / 100.0) * df["n"]
        df["laplace_accuracy_pct"] = ((correct_approx + 1) / (df["n"] + 2) * 100).round(2)

    # Accuracy multiplier: 55% Laplace → 1.10x, 45% → 0.90x
    accuracy_multiplier = df["laplace_accuracy_pct"] / 50.0

    # log10 sample weight — rewards larger samples sub-linearly
    sample_weight = df["n"].apply(lambda x: np.log10(x) if x > 0 else 0)

    df["edge_quality_score"] = (
        df["avg_signed_edge_pct"]
        * sample_weight
        * accuracy_multiplier
    ).round(4)

    df["sample_label"] = df["n"].apply(lambda x: sample_label(int(x)))

    return df


def normalize_baseline_columns(df: pd.DataFrame, baseline_level: str) -> pd.DataFrame:
    """
    Ensure every baseline output has the same columns.
    Missing dimension columns are set to None.
    """
    df = df.copy()
    df["baseline_level"] = baseline_level
    df["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds")

    for col in BASELINE_COLUMNS:
        if col not in df.columns:
            df[col] = None

    return df[BASELINE_COLUMNS]


def build_baseline(
    df: pd.DataFrame,
    baseline_level: str,
    group_cols: list[str],
    min_n: int,
) -> pd.DataFrame:
    """
    Generic baseline builder.
    Computes both raw accuracy_pct and Laplace-smoothed laplace_accuracy_pct.
    """
    if df.empty:
        return pd.DataFrame(columns=BASELINE_COLUMNS)

    grouped = (
        df.groupby(group_cols, dropna=False, observed=True)
        .agg(
            n=(                     "signal_id",        "count"),
            unique_signal_dates=(   "signal_date",      "nunique"),
            unique_snapshots=(      "snapshot_filename", "nunique"),
            accuracy_pct=(          "direction_correct",
                                    lambda x: round(x.mean() * 100, 2)),
            laplace_accuracy_pct=(  "direction_correct",
                                    lambda x: round((x.sum() + 1) / (len(x) + 2) * 100, 2)),
            avg_raw_return_pct=(    "price_return_pct", "mean"),
            avg_signed_edge_pct=(   "signed_edge_pct",  "mean"),
            median_signed_edge_pct=("signed_edge_pct",  "median"),
            avg_abs_return_pct=(    "abs_return_pct",   "mean"),
        )
        .reset_index()
    )

    grouped = grouped[grouped["n"] >= min_n]

    if grouped.empty:
        return pd.DataFrame(columns=BASELINE_COLUMNS)

    for col in [
        "avg_raw_return_pct",
        "avg_signed_edge_pct",
        "median_signed_edge_pct",
        "avg_abs_return_pct",
    ]:
        grouped[col] = grouped[col].round(4)

    grouped = add_quality_columns(grouped)
    grouped = normalize_baseline_columns(grouped, baseline_level)

    return grouped


# ── BASELINE BUILDERS ────────────────────────────────────────────────────────

def build_all_baselines(df: pd.DataFrame) -> pd.DataFrame:
    """
    Build all reusable historical baselines.

    Spec format: (baseline_level_name, group_cols, min_n)
    """
    # Only run confluence specs if those columns are present and non-null
    has_confluence = (
        "bullish_type_count" in df.columns
        and df["bullish_type_count"].notna().any()
    )

    baseline_specs = [
        # ── Broad baselines ───────────────────────────────────────────────────
        ("OVERALL_HORIZON",
         ["horizon"],
         MIN_N_TO_STORE),

        ("SIGNAL_TYPE_HORIZON",
         ["signal_type", "horizon"],
         MIN_N_TO_STORE),

        ("SIGNAL_DIRECTION_HORIZON",
         ["signal_type", "signal_direction", "horizon"],
         MIN_N_TO_STORE),

        # ── DTE baselines  (core thesis: price velocity by time-to-expiry) ───
        ("SIGNAL_DTE_HORIZON",
         ["signal_type", "dte_bucket", "horizon"],
         MIN_N_TO_STORE),

        ("SIGNAL_DIRECTION_DTE_HORIZON",
         ["signal_type", "signal_direction", "dte_bucket", "horizon"],
         MIN_N_TO_STORE),

        ("SECTOR_DTE_HORIZON",
         ["sector", "signal_type", "dte_bucket", "horizon"],
         MIN_N_TO_STORE),

        # ── Sector baselines ──────────────────────────────────────────────────
        ("SECTOR_SIGNAL_HORIZON",
         ["sector", "signal_type", "horizon"],
         MIN_N_TO_STORE),

        ("SECTOR_DIRECTION_HORIZON",
         ["sector", "signal_type", "signal_direction", "horizon"],
         MIN_N_TO_STORE),

        # ── Industry baselines ────────────────────────────────────────────────
        ("INDUSTRY_SIGNAL_HORIZON",
         ["sector", "industry", "signal_type", "horizon"],
         MIN_N_TO_STORE),

        ("INDUSTRY_DIRECTION_HORIZON",
         ["sector", "industry", "signal_type", "signal_direction", "horizon"],
         MIN_N_TO_STORE),

        # ── Ticker baselines ──────────────────────────────────────────────────
        ("TICKER_SIGNAL_HORIZON",
         ["ticker", "sector", "industry", "signal_type", "horizon"],
         MIN_N_TICKER_TO_STORE),

        ("TICKER_DIRECTION_HORIZON",
         ["ticker", "sector", "industry", "signal_type", "signal_direction", "horizon"],
         MIN_N_TICKER_TO_STORE),

        ("TICKER_DTE_HORIZON",
         ["ticker", "sector", "industry", "signal_type", "dte_bucket", "horizon"],
         MIN_N_TICKER_TO_STORE),

        # ── Strength baselines ────────────────────────────────────────────────
        ("STRENGTH_BUCKET_HORIZON",
         ["signal_type", "horizon", "strength_bucket"],
         MIN_N_TO_STORE),

        ("STRENGTH_DIRECTION_HORIZON",
         ["signal_type", "signal_direction", "horizon", "strength_bucket"],
         MIN_N_TO_STORE),

        ("SECTOR_STRENGTH_HORIZON",
         ["sector", "signal_type", "horizon", "strength_bucket"],
         MIN_N_TO_STORE),
    ]

    # ── Confluence baselines (added when signal_confluence data is present) ───
    confluence_specs = [
        # Does having more signal types agree improve accuracy?
        ("CONFLUENCE_HORIZON",
         ["bullish_type_count", "signal_type", "horizon"],
         MIN_N_TO_STORE),

        # Confluence × DTE — the core multi-signal thesis sliced by time horizon
        ("CONFLUENCE_DTE_HORIZON",
         ["bullish_type_count", "signal_type", "dte_bucket", "horizon"],
         MIN_N_TO_STORE),

        # Confluence × sector — do some sectors respond more strongly to consensus?
        ("CONFLUENCE_SECTOR_HORIZON",
         ["bullish_type_count", "sector", "signal_type", "horizon"],
         MIN_N_TO_STORE),
    ]

    if has_confluence:
        baseline_specs += confluence_specs

    all_frames = []

    for baseline_level, group_cols, min_n in baseline_specs:
        baseline_df = build_baseline(
            df=df,
            baseline_level=baseline_level,
            group_cols=group_cols,
            min_n=min_n,
        )
        print(f"{baseline_level:<35} rows: {len(baseline_df):,}")
        all_frames.append(baseline_df)

    non_empty_frames = [f for f in all_frames if not f.empty]

    if not non_empty_frames:
        return pd.DataFrame(columns=BASELINE_COLUMNS)

    return pd.concat(non_empty_frames, ignore_index=True).convert_dtypes(dtype_backend="numpy_nullable")


# ── SAVE BASELINES ───────────────────────────────────────────────────────────

def save_baselines(conn: sqlite3.Connection, baselines: pd.DataFrame) -> None:
    """
    Rebuild baseline_performance table from scratch.

    This is intentional:
      - baselines are derived data
      - raw source of truth remains signals + outcomes
      - rebuilding keeps the table clean and current
    """
    conn.execute("DROP TABLE IF EXISTS baseline_performance")

    conn.execute(
        """
        CREATE TABLE baseline_performance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            baseline_level TEXT NOT NULL,

            ticker TEXT,
            sector TEXT,
            industry TEXT,
            signal_type TEXT,
            signal_direction TEXT,
            horizon TEXT,
            strength_bucket TEXT,
            dte_bucket TEXT,
            bullish_type_count INTEGER,

            n INTEGER NOT NULL,
            unique_signal_dates INTEGER,
            unique_snapshots INTEGER,

            accuracy_pct REAL,
            laplace_accuracy_pct REAL,
            avg_raw_return_pct REAL,
            avg_signed_edge_pct REAL,
            median_signed_edge_pct REAL,
            avg_abs_return_pct REAL,
            edge_quality_score REAL,

            sample_label TEXT,
            updated_at TEXT NOT NULL
        )
        """
    )

    if not baselines.empty:
        insert_cols = BASELINE_COLUMNS
        placeholders = ", ".join(["?"] * len(insert_cols))
        col_sql = ", ".join(insert_cols)

        def _to_python_scalar(v):
            """
            Convert pandas / numpy scalars to native Python types so SQLite
            stores them as INTEGER / REAL / TEXT instead of BLOBs.

            Without this, numpy.int64 / numpy.float64 values (produced by
            convert_dtypes) can end up serialised as raw bytes, causing
            'TypeError: unsupported format string passed to bytes.__format__'
            when the rows are read back and formatted.
            """
            try:
                if pd.isna(v):
                    return None
            except (TypeError, ValueError):
                pass
            if hasattr(v, "item"):   # numpy scalars: int64, float64, bool_, …
                return v.item()
            if hasattr(v, "as_py"):  # pyarrow scalars
                return v.as_py()
            return v

        rows = [
            tuple(_to_python_scalar(v) for v in row)
            for row in baselines[insert_cols].itertuples(index=False, name=None)
        ]

        conn.executemany(
            f"""
            INSERT INTO baseline_performance ({col_sql})
            VALUES ({placeholders})
            """,
            rows,
        )

    conn.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_base_level
            ON baseline_performance (baseline_level);

        CREATE INDEX IF NOT EXISTS idx_base_signal
            ON baseline_performance (signal_type, signal_direction, horizon);

        CREATE INDEX IF NOT EXISTS idx_base_sector
            ON baseline_performance (sector, signal_type, horizon);

        CREATE INDEX IF NOT EXISTS idx_base_industry
            ON baseline_performance (industry, signal_type, horizon);

        CREATE INDEX IF NOT EXISTS idx_base_ticker
            ON baseline_performance (ticker, signal_type, horizon);

        CREATE INDEX IF NOT EXISTS idx_base_strength
            ON baseline_performance (signal_type, horizon, strength_bucket);

        CREATE INDEX IF NOT EXISTS idx_base_quality
            ON baseline_performance (edge_quality_score);

        CREATE INDEX IF NOT EXISTS idx_base_sample
            ON baseline_performance (sample_label);
        """
    )

    conn.commit()


# ── SUMMARY ──────────────────────────────────────────────────────────────────

def print_summary(conn: sqlite3.Connection) -> None:
    print("\n" + "=" * 90)
    print("BASELINE PERFORMANCE SUMMARY")
    print("=" * 90)

    total = conn.execute(
        "SELECT COUNT(*) FROM baseline_performance"
    ).fetchone()[0]

    print(f"Total baseline rows: {total:,}")

    rows = conn.execute(
        """
        SELECT baseline_level, COUNT(*) AS row_count
        FROM baseline_performance
        GROUP BY baseline_level
        ORDER BY row_count DESC
        """
    ).fetchall()

    print("\nRows by baseline level:")
    for baseline_level, row_count in rows:
        print(f"  {baseline_level:<32} {row_count:>8,}")

    print("\nTop baseline rows by edge_quality_score:")
    top_rows = conn.execute(
        """
        SELECT
            baseline_level,
            ticker,
            sector,
            industry,
            signal_type,
            signal_direction,
            horizon,
            strength_bucket,
            n,
            accuracy_pct,
            avg_signed_edge_pct,
            median_signed_edge_pct,
            avg_abs_return_pct,
            edge_quality_score,
            sample_label
        FROM baseline_performance
        ORDER BY edge_quality_score DESC
        LIMIT 20
        """
    ).fetchall()

    for r in top_rows:
        print(
            f"  {r['baseline_level']:<28} "
            f"ticker={r['ticker'] or '-':<6} "
            f"sector={r['sector'] or '-':<24} "
            f"industry={r['industry'] or '-':<34} "
            f"type={r['signal_type'] or '-':<18} "
            f"dir={r['signal_direction'] or '-':<7} "
            f"hz={r['horizon'] or '-':<9} "
            f"bucket={r['strength_bucket'] or '-':<10} "
            f"n={r['n']:<6} "
            f"acc={r['accuracy_pct']:<6.2f} "
            f"avg_edge={r['avg_signed_edge_pct']:<8.2f} "
            f"med_edge={r['median_signed_edge_pct']:<8.2f} "
            f"abs={r['avg_abs_return_pct']:<8.2f} "
            f"score={r['edge_quality_score']:<8.2f} "
            f"{r['sample_label']}"
        )

    print("=" * 90)


# ── MAIN ─────────────────────────────────────────────────────────────────────

def main() -> None:
    print("build_backtest_baselines.py — starting")
    print(f"Database: {DB_PATH}")

    conn = connect_db()

    try:
        df = load_joined_outcomes(conn)

        if df.empty:
            print("No resolved outcome rows found. Nothing to build.")
            return

        print(f"Loaded resolved outcome rows: {len(df):,}")
        print("Building baselines...\n")

        baselines = build_all_baselines(df)

        print(f"\nSaving baseline rows: {len(baselines):,}")
        save_baselines(conn, baselines)

        print_summary(conn)

    finally:
        conn.close()

    print("\nbuild_backtest_baselines.py — done")


if __name__ == "__main__":
    main()