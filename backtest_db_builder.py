"""
backtest_analysis.py
────────────────────
Standalone analysis script for option_project_x.

Scans BACKUPS_DIR for daily snapshot .db files (options_YYYYMMDD_HHMMSS.db),
extracts four categories of signals from each, attaches forward price outcomes
from OHLCV.db, and writes everything to backtest_results.db for querying and
eventual visualization.

Run daily (or on-demand).  Already-processed snapshots are skipped via the
processed_snapshots table, so re-running is always safe and cheap.

Signal types extracted
  MARKET_STRUCTURE  — displacement + imbalance scoring (mirrors market_structure.py)
  UNUSUAL_FLOW      — unusual volume events per unusualness tier
  OI_DELTA          — day-over-day open-interest changes from snapshot_diff
  CHAIN_IMBALANCE   — OTM premium ratio and put/call OI tilt from option_chain

Outcome horizons attached from OHLCV.db
  1d, 3d, 5d, 10d, 30d (trading days), at_expiry (nearest close ≤ expiry date)

Outcomes are filled incrementally — a signal written today gets its 30d outcome
filled on the next run after that date has OHLCV data.  Nothing is ever overwritten.
"""

import json
import logging
import re
import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

# ── Configuration — edit these paths to match your environment ────────────────

BACKUPS_DIR      = Path(r"G:\OptionDBs_Backups")
OHLCV_DB_PATH    = Path(__file__).parent / "OHLCV.db"
BACKTEST_DB_PATH = Path(__file__).parent / "backtest_results.db"

# Minimum DTE per signal type (set to 0 to capture everything)
MIN_DTE_MARKET_STRUCTURE = 30   # matches the display page filter
MIN_DTE_UNUSUAL_FLOW     = 0
MIN_DTE_OI_DELTA         = 0
MIN_DTE_CHAIN_IMBALANCE  = 0

# Minimum OI on either side to include a market-structure row (matches display page)
MIN_SIDE_OI = 5_000

# Minimum combined OTM premium ($) to include a chain-imbalance row.
# Filters out tickers with negligible options activity that would add noise.
# Tune this threshold upward as your dataset grows and you want tighter quality.
MIN_OTM_TOTAL_CHAIN_IMBALANCE = 50_000

# Forward return horizons in trading days
OUTCOME_HORIZONS = [1, 3, 5, 10, 30]

# Unusualness tier → normalised strength score (0→1)
UNUSUALNESS_STRENGTH: dict[str, float] = {
    "4-5x":  1 / 7,
    "5-7x":  2 / 7,
    "7-10x": 3 / 7,
    "10-20x": 4 / 7,
    "20-40x": 5 / 7,
    "40-60x": 6 / 7,
    "60x":    7 / 7,
}

SNAPSHOT_RE = re.compile(r"options_(\d{8})_(\d{6})\.db$", re.IGNORECASE)

# ── Logging ───────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
#  PHASE 1 — DB INITIALISATION
# ─────────────────────────────────────────────────────────────────────────────

def init_backtest_db(conn: sqlite3.Connection) -> None:
    """Create all tables and indexes if they don't already exist."""
    conn.executescript("""
        -- ── Incremental tracker ─────────────────────────────────────────────
        CREATE TABLE IF NOT EXISTS processed_snapshots (
            snapshot_filename       TEXT    PRIMARY KEY,
            processed_at            TEXT    NOT NULL,   -- ISO-8601 UTC
            signal_rows_extracted   INTEGER NOT NULL DEFAULT 0
        );

        -- ── Unified signal log ───────────────────────────────────────────────
        CREATE TABLE IF NOT EXISTS signals (
            id                      INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_filename       TEXT    NOT NULL,
            signal_date             TEXT    NOT NULL,   -- YYYY-MM-DD
            ticker                  TEXT    NOT NULL,
            expiration_date         TEXT    NOT NULL,   -- YYYY-MM-DD
            days_to_expiry          INTEGER,
            sector                  TEXT,
            industry                TEXT,

            -- Signal classification
            signal_type             TEXT    NOT NULL,
            -- MARKET_STRUCTURE | UNUSUAL_FLOW | OI_DELTA | CHAIN_IMBALANCE

            signal_direction        TEXT,
            -- BULLISH | BEARISH | NEUTRAL

            signal_strength         REAL,
            -- 0.0 → 1.0, normalised per-type (see extraction functions)

            -- Key numeric fields promoted to first-class columns for easy querying
            spot_price              REAL,
            dominant_strike         REAL,
            strike_distance_pct     REAL,   -- (dominant_strike/spot - 1) * 100
            oi_concentration_ratio  REAL,   -- top-strike OI / total-side OI
            total_premium           REAL,

            -- Full signal detail; schema varies by signal_type
            raw_json                TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_sig_ticker  ON signals (ticker);
        CREATE INDEX IF NOT EXISTS idx_sig_type    ON signals (signal_type);
        CREATE INDEX IF NOT EXISTS idx_sig_date    ON signals (signal_date);
        CREATE INDEX IF NOT EXISTS idx_sig_expiry  ON signals (expiration_date);
        CREATE INDEX IF NOT EXISTS idx_sig_snap    ON signals (snapshot_filename);
        CREATE INDEX IF NOT EXISTS idx_sig_dir     ON signals (signal_direction);

        -- ── Forward-return outcomes ──────────────────────────────────────────
        CREATE TABLE IF NOT EXISTS outcomes (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            signal_id           INTEGER NOT NULL REFERENCES signals(id),
            horizon             TEXT    NOT NULL,
            -- '1d' | '3d' | '5d' | '10d' | '30d' | 'at_expiry'

            spot_at_signal      REAL,
            spot_at_horizon     REAL,
            price_return_pct    REAL,
            direction_correct   INTEGER,
            -- 1 = signal direction matched price move, 0 = wrong, NULL = pending

            resolved_at         TEXT,   -- YYYY-MM-DD when this row was filled

            UNIQUE (signal_id, horizon)
        );

        CREATE INDEX IF NOT EXISTS idx_out_signal  ON outcomes (signal_id);
        CREATE INDEX IF NOT EXISTS idx_out_horizon ON outcomes (horizon);

        -- ── Missing OHLCV coverage log ───────────────────────────────────────
        CREATE TABLE IF NOT EXISTS missing_ohlcv_log (
            ticker          TEXT    PRIMARY KEY,
            first_seen_date TEXT    NOT NULL,
            last_seen_date  TEXT    NOT NULL,
            snapshot_count  INTEGER NOT NULL DEFAULT 1
        );

        -- ── Signal confluence ────────────────────────────────────────────────
        -- One row per (snapshot, ticker, expiration_date).
        -- Summarises how many distinct signal TYPES fired, and in which direction,
        -- so the baseline builder can slice by confluence strength.
        --
        -- *_type_count counts distinct signal types (max 4), not individual rows,
        -- so UNUSUAL_FLOW with both a CALL and a PUT row counts as 1 type, not 2.
        CREATE TABLE IF NOT EXISTS signal_confluence (
            id                      INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_filename       TEXT    NOT NULL,
            signal_date             TEXT    NOT NULL,
            ticker                  TEXT    NOT NULL,
            expiration_date         TEXT    NOT NULL,
            days_to_expiry          INTEGER,
            sector                  TEXT,
            industry                TEXT,

            -- Distinct signal-type counts by direction
            total_type_count        INTEGER NOT NULL DEFAULT 0,
            bullish_type_count      INTEGER NOT NULL DEFAULT 0,
            bearish_type_count      INTEGER NOT NULL DEFAULT 0,

            -- Boolean flags: which signal types are present?
            has_market_structure    INTEGER NOT NULL DEFAULT 0,
            has_unusual_flow        INTEGER NOT NULL DEFAULT 0,
            has_oi_delta            INTEGER NOT NULL DEFAULT 0,
            has_chain_imbalance     INTEGER NOT NULL DEFAULT 0,

            -- Per-type dominant direction (NULL = type not present)
            market_structure_dir    TEXT,
            unusual_flow_dir        TEXT,
            oi_delta_dir            TEXT,
            chain_imbalance_dir     TEXT,

            -- Overall consensus across all types
            consensus_direction     TEXT,   -- BULLISH | BEARISH | MIXED | NEUTRAL
            consensus_pct           REAL,   -- % of types agreeing on consensus direction
            avg_signal_strength     REAL,

            UNIQUE (snapshot_filename, ticker, expiration_date)
        );

        CREATE INDEX IF NOT EXISTS idx_conf_snap   ON signal_confluence (snapshot_filename);
        CREATE INDEX IF NOT EXISTS idx_conf_ticker ON signal_confluence (ticker);
        CREATE INDEX IF NOT EXISTS idx_conf_date   ON signal_confluence (signal_date);
        CREATE INDEX IF NOT EXISTS idx_conf_expiry ON signal_confluence (expiration_date);
        CREATE INDEX IF NOT EXISTS idx_conf_bull   ON signal_confluence (bullish_type_count);
        CREATE INDEX IF NOT EXISTS idx_conf_cons   ON signal_confluence (consensus_direction);
    """)
    conn.commit()


# ─────────────────────────────────────────────────────────────────────────────
#  PHASE 2 — SNAPSHOT DISCOVERY & INCREMENTAL TRACKING
# ─────────────────────────────────────────────────────────────────────────────

def discover_snapshots(backups_dir: Path) -> list[tuple[date, Path, str]]:
    """
    Scan backups_dir for options_YYYYMMDD_HHMMSS.db files.
    Returns a list of (snapshot_date, path, filename) sorted oldest-first.
    Non-matching filenames are silently ignored.
    """
    results = []
    for f in backups_dir.glob("options_*.db"):
        m = SNAPSHOT_RE.match(f.name)
        if m:
            snap_date = datetime.strptime(m.group(1), "%Y%m%d").date()
            results.append((snap_date, f, f.name))
    results.sort(key=lambda x: x[0])
    return results


def get_processed_filenames(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT snapshot_filename FROM processed_snapshots"
    ).fetchall()
    return {r[0] for r in rows}


def mark_processed(
    conn: sqlite3.Connection, filename: str, signal_count: int
) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO processed_snapshots
            (snapshot_filename, processed_at, signal_rows_extracted)
        VALUES (?, ?, ?)
        """,
        (filename, datetime.utcnow().isoformat(), signal_count),
    )
    conn.commit()


# ─────────────────────────────────────────────────────────────────────────────
#  PHASE 3 — OHLCV HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def get_ticker_ohlcv(
    ohlcv_conn: sqlite3.Connection, ticker: str
) -> pd.DataFrame:
    """Return a date-sorted OHLCV DataFrame for ticker, or an empty df."""
    return pd.read_sql_query(
        "SELECT date, close FROM ohlcv WHERE symbol = ? ORDER BY date",
        ohlcv_conn,
        params=[ticker],
    )


def get_forward_close(
    trading_dates: list[str],
    close_map: dict[str, float],
    signal_date_str: str,
    n_trading_days: int,
) -> Optional[float]:
    """
    Find the close price exactly n trading days after signal_date.
    If signal_date is not itself a trading day, anchors to the next available
    trading day and counts forward from there.
    Returns None when the target date isn't in OHLCV yet.
    """
    base_idx: Optional[int] = None
    for i, d in enumerate(trading_dates):
        if d >= signal_date_str:
            base_idx = i
            break
    if base_idx is None:
        return None
    target_idx = base_idx + n_trading_days
    if target_idx >= len(trading_dates):
        return None
    return close_map.get(trading_dates[target_idx])


def get_expiry_close(
    trading_dates: list[str],
    close_map: dict[str, float],
    expiration_date_str: str,
) -> Optional[float]:
    """Return close on the last trading day on/before expiry, but only after expiry is reachable."""
    if not trading_dates:
        return None

    latest_ohlcv_date = trading_dates[-1]

    if latest_ohlcv_date < expiration_date_str:
        return None

    candidates = [d for d in trading_dates if d <= expiration_date_str]
    if not candidates:
        return None

    return close_map.get(candidates[-1])


# ─────────────────────────────────────────────────────────────────────────────
#  SHARED HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def _pct_distance(strike, spot) -> Optional[float]:
    """(strike / spot - 1) * 100  — returns None on bad inputs."""
    try:
        s = float(spot)
        if s == 0:
            return None
        return round((float(strike) / s - 1.0) * 100.0, 4)
    except Exception:
        return None


def _safe_ratio(numerator, denominator) -> Optional[float]:
    """numerator / denominator — returns None on bad inputs or zero denominator."""
    try:
        d = float(denominator)
        if d == 0:
            return None
        return round(float(numerator) / d, 6)
    except Exception:
        return None


def _safe_int(val) -> Optional[int]:
    """
    Convert val to int, returning None only for NaN or None.

    The previous ``int(val) if val else None`` pattern silently dropped
    legitimate 0-DTE contracts because ``if 0`` is False in Python, causing
    them to appear as NULL days_to_expiry in the DB.  This version only maps
    NaN / None → None; every real integer including 0 is preserved.
    """
    try:
        if pd.isna(val):
            return None
    except (TypeError, ValueError):
        pass
    if val is None:
        return None
    return int(val)


def _safe_float(val) -> Optional[float]:
    """
    Convert val to float, returning None for NaN / None / falsy values.
    Prevents NaN leaking into raw_json dicts where json.dumps would emit
    the non-standard token ``NaN`` instead of ``null``.
    """
    try:
        if pd.isna(val):
            return None
    except (TypeError, ValueError):
        pass
    return float(val) if val else None


def _safe_str(val) -> Optional[str]:
    """
    Return None for NaN / pd.NA / None, otherwise str(val).

    sqlite3's executemany raises ProgrammingError("You did not supply a value
    for binding parameter :X") when a named-parameter dict value is pd.NA
    (pandas' NA sentinel for nullable string columns).  Routing every text
    field read from a pandas row through this helper prevents that crash.
    """
    try:
        if pd.isna(val):
            return None
    except (TypeError, ValueError):
        pass
    return str(val) if val is not None else None


# ─────────────────────────────────────────────────────────────────────────────
#  PHASE 4 — SIGNAL EXTRACTION
# ─────────────────────────────────────────────────────────────────────────────

# ── 4a  MARKET STRUCTURE ─────────────────────────────────────────────────────

def extract_market_structure_signals(
    snap_conn: sqlite3.Connection,
    snapshot_filename: str,
    signal_date: date,
) -> list[dict]:
    """
    Replicates the displacement + imbalance scoring from market_structure.py.
    One signal row per (ticker, expiration_date) that passes the DTE / OI filters.

    signal_strength is the score normalised to 0→1 within this snapshot's
    population, so it's comparable across snapshots of similar size.
    """
    df = pd.read_sql_query(
        f"""
        SELECT
            ms.ticker,  ms.expiration_date,  ms.days_to_expiry,
            ms.sector,  ms.industry,
            ms.pairedness, ms.avg_oi, ms.pct_diff,

            oc.spot_price,
            oc.call_OI_sum,         oc.put_OI_sum,
            oc.call_OI_OI,          oc.put_OI_OI,
            oc.call_strike_OI,      oc.call_premium_OI,
            oc.call_strike_OI_2nd,  oc.call_premium_OI_2nd,
            oc.call_strike_OI_3rd,  oc.call_premium_OI_3rd,
            oc.put_strike_OI,       oc.put_premium_OI,
            oc.put_strike_OI_2nd,   oc.put_premium_OI_2nd,
            oc.put_strike_OI_3rd,   oc.put_premium_OI_3rd,
            oc.otm_call_premium_total,
            oc.otm_put_premium_total
        FROM market_structure_report ms
        LEFT JOIN option_chain oc
          ON ms.ticker = oc.ticker AND ms.expiration_date = oc.expiration_date
        WHERE ms.days_to_expiry >= {MIN_DTE_MARKET_STRUCTURE}
          AND (oc.call_OI_sum >= {MIN_SIDE_OI} OR oc.put_OI_sum >= {MIN_SIDE_OI})
        """,
        snap_conn,
    )

    if df.empty:
        return []

    num_cols = [
        "spot_price", "call_OI_sum", "put_OI_sum", "call_OI_OI", "put_OI_OI",
        "call_strike_OI",     "call_premium_OI",
        "call_strike_OI_2nd", "call_premium_OI_2nd",
        "call_strike_OI_3rd", "call_premium_OI_3rd",
        "put_strike_OI",      "put_premium_OI",
        "put_strike_OI_2nd",  "put_premium_OI_2nd",
        "put_strike_OI_3rd",  "put_premium_OI_3rd",
        "otm_call_premium_total", "otm_put_premium_total",
    ]
    for c in num_cols:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0)

    spot = df["spot_price"].replace(0, np.nan)

    def disp(strike_col: str, prem_col: str) -> pd.Series:
        return ((df[strike_col] / spot) - 1.0) * df[prem_col]

    displacement = (
        disp("call_strike_OI",     "call_premium_OI")
        + disp("call_strike_OI_2nd", "call_premium_OI_2nd")
        + disp("call_strike_OI_3rd", "call_premium_OI_3rd")
        + disp("put_strike_OI",      "put_premium_OI")
        + disp("put_strike_OI_2nd",  "put_premium_OI_2nd")
        + disp("put_strike_OI_3rd",  "put_premium_OI_3rd")
    ).fillna(0.0)

    total_call_prem = df["call_premium_OI"] + df["call_premium_OI_2nd"] + df["call_premium_OI_3rd"]
    total_put_prem  = df["put_premium_OI"]  + df["put_premium_OI_2nd"]  + df["put_premium_OI_3rd"]
    total_prem      = total_call_prem + total_put_prem

    imbalance = (
        (total_call_prem - total_put_prem).abs() / total_prem.replace(0, np.nan)
    ).fillna(0.0)

    # Identical boosts to market_structure.py
    score = (
        displacement.abs()
        * (1.0 + 0.80 * imbalance.rank(pct=True).fillna(0.0))
        * (1.0 + 0.40 * total_prem.rank(pct=True).fillna(0.0))
        * (1.0 + 0.30 * df["days_to_expiry"].rank(pct=True).fillna(0.0))
    )

    score_max = score.max()
    strength  = (score / score_max).fillna(0.0) if score_max > 0 else score * 0.0

    signal_date_str = signal_date.isoformat()
    rows = []

    for i, r in df.iterrows():
        is_bullish = displacement.iloc[i] >= 0
        direction  = "BULLISH" if is_bullish else "BEARISH"

        dom_strike = r["call_strike_OI"] if is_bullish else r["put_strike_OI"]
        dom_oi     = r["call_OI_OI"]     if is_bullish else r["put_OI_OI"]
        oi_sum     = r["call_OI_sum"]    if is_bullish else r["put_OI_sum"]

        raw = {
            "displacement_score": round(float(displacement.iloc[i]), 4),
            "imbalance_pct":      round(float(imbalance.iloc[i]) * 100, 2),
            "imbalance_side":     "CALL" if total_call_prem.iloc[i] > total_put_prem.iloc[i] else "PUT",
            "score":              round(float(score.iloc[i]), 4),
            "pairedness":         _safe_float(r["pairedness"]),
            "avg_oi":             _safe_float(r["avg_oi"]),
            "pct_diff":           _safe_float(r["pct_diff"]),
            "call_OI_sum":        int(r["call_OI_sum"]),
            "put_OI_sum":         int(r["put_OI_sum"]),
            "total_call_prem":    int(total_call_prem.iloc[i]),
            "total_put_prem":     int(total_put_prem.iloc[i]),
            "otm_call_prem":      int(r["otm_call_premium_total"]),
            "otm_put_prem":       int(r["otm_put_premium_total"]),
            "top_strikes": {
                "call": [r["call_strike_OI"], r["call_strike_OI_2nd"], r["call_strike_OI_3rd"]],
                "put":  [r["put_strike_OI"],  r["put_strike_OI_2nd"],  r["put_strike_OI_3rd"]],
            },
        }

        rows.append({
            "snapshot_filename":      snapshot_filename,
            "signal_date":            signal_date_str,
            "ticker":                 _safe_str(r["ticker"]),
            "expiration_date":        _safe_str(r["expiration_date"]),
            "days_to_expiry":         _safe_int(r["days_to_expiry"]),
            "sector":                 _safe_str(r["sector"]),
            "industry":               _safe_str(r["industry"]),
            "signal_type":            "MARKET_STRUCTURE",
            "signal_direction":       direction,
            "signal_strength":        round(float(strength.iloc[i]), 6),
            "spot_price":             float(r["spot_price"]) if r["spot_price"] else None,
            "dominant_strike":        float(dom_strike)      if dom_strike      else None,
            "strike_distance_pct":    _pct_distance(dom_strike, r["spot_price"]),
            "oi_concentration_ratio": _safe_ratio(dom_oi, oi_sum),
            "total_premium":          float(total_prem.iloc[i]),
            "raw_json":               json.dumps(raw),
        })

    return rows


# ── 4b  UNUSUAL FLOW ─────────────────────────────────────────────────────────

def extract_unusual_flow_signals(
    snap_conn: sqlite3.Connection,
    snapshot_filename: str,
    signal_date: date,
) -> list[dict]:
    """
    One signal row per (ticker, expiration_date, side) row in unusual_volume_report.
    signal_strength is derived from the unusualness tier (4-5x=low → 60x=high).
    """
    df = pd.read_sql_query(
        """
        SELECT
            u.ticker,  u.expiration_date,  u.side,
            u.strike,  u.volume,  u.openInterest,
            u.unusualness,  u.total_spent,
            u.sector,  u.industry,
            oc.spot_price,  oc.call_OI_sum,  oc.put_OI_sum
        FROM unusual_volume_report u
        LEFT JOIN option_chain oc
          ON u.ticker = oc.ticker AND u.expiration_date = oc.expiration_date
        """,
        snap_conn,
    )

    if df.empty:
        return []

    today = pd.Timestamp(signal_date)
    df["expiration_date"] = pd.to_datetime(df["expiration_date"], errors="coerce")
    df["days_to_expiry"]  = (df["expiration_date"] - today).dt.days.clip(lower=0).fillna(0).astype(int)
    df["expiration_date"] = df["expiration_date"].dt.strftime("%Y-%m-%d")
    df["side"]            = df["side"].str.strip().str.upper()

    for c in ["strike", "volume", "openInterest", "total_spent",
              "spot_price", "call_OI_sum", "put_OI_sum"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0)

    signal_date_str = signal_date.isoformat()
    rows = []

    for _, r in df.iterrows():
        side      = r["side"]
        direction = "BULLISH" if side == "CALL" else ("BEARISH" if side == "PUT" else "NEUTRAL")
        strength  = UNUSUALNESS_STRENGTH.get(r["unusualness"], 0.0)
        oi_side   = r["call_OI_sum"] if side == "CALL" else r["put_OI_sum"]

        raw = {
            "side":         side,
            "strike":       float(r["strike"]),
            "volume":       int(r["volume"]),
            "openInterest": int(r["openInterest"]),
            "unusualness":  _safe_str(r["unusualness"]),
            "total_spent":  int(r["total_spent"]),
            "vol_oi_ratio": _safe_ratio(r["volume"], r["openInterest"]),
            "strike_pct":   _pct_distance(r["strike"], r["spot_price"]),
        }

        rows.append({
            "snapshot_filename":      snapshot_filename,
            "signal_date":            signal_date_str,
            "ticker":                 _safe_str(r["ticker"]),
            "expiration_date":        _safe_str(r["expiration_date"]),
            "days_to_expiry":         int(r["days_to_expiry"]),
            "sector":                 _safe_str(r["sector"]),
            "industry":               _safe_str(r["industry"]),
            "signal_type":            "UNUSUAL_FLOW",
            "signal_direction":       direction,
            "signal_strength":        strength,
            "spot_price":             float(r["spot_price"]) if r["spot_price"] else None,
            "dominant_strike":        float(r["strike"])     if r["strike"]     else None,
            "strike_distance_pct":    _pct_distance(r["strike"], r["spot_price"]),
            "oi_concentration_ratio": _safe_ratio(r["openInterest"], oi_side),
            "total_premium":          float(r["total_spent"]),
            "raw_json":               json.dumps(raw),
        })

    return rows


# ── 4c  OI DELTA ─────────────────────────────────────────────────────────────

def extract_oi_delta_signals(
    snap_conn: sqlite3.Connection,
    snapshot_filename: str,
    signal_date: date,
) -> list[dict]:
    """
    One signal row per (ticker, expiration_date) in snapshot_diff where at least
    one side had an OI change.  Tracks day-over-day accumulation velocity.

    signal_direction  BULLISH if net call OI growth > net put OI growth, else BEARISH.
    signal_strength   |net_delta| / total_current_OI  (capped at 1.0).
    dominant_strike   pulled from option_chain for the same ticker/expiry.
    """
    df = pd.read_sql_query(
        """
        SELECT
            sd.ticker,  sd.expiration_date,  sd.days_to_expiry,
            sd.sector,  sd.industry,
            sd.snapshot_prev,
            sd.spot_prev,  sd.spot_curr,  sd.spot_chg_pct,
            sd.call_oi_prev,  sd.call_oi_curr,  sd.call_oi_delta,
            sd.put_oi_prev,   sd.put_oi_curr,   sd.put_oi_delta,
            oc.call_strike_OI,  oc.put_strike_OI,
            oc.call_OI_sum,     oc.put_OI_sum
        FROM snapshot_diff sd
        LEFT JOIN option_chain oc
          ON sd.ticker = oc.ticker AND sd.expiration_date = oc.expiration_date
        WHERE (sd.call_oi_delta != 0 OR sd.put_oi_delta != 0)
        """,
        snap_conn,
    )

    if df.empty:
        return []

    for c in ["spot_prev", "spot_curr", "spot_chg_pct",
              "call_oi_prev", "call_oi_curr", "call_oi_delta",
              "put_oi_prev",  "put_oi_curr",  "put_oi_delta",
              "call_OI_sum",  "put_OI_sum",
              "call_strike_OI", "put_strike_OI"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0)

    signal_date_str = signal_date.isoformat()
    rows = []

    for _, r in df.iterrows():
        net_delta  = float(r["call_oi_delta"]) - float(r["put_oi_delta"])
        total_oi   = float(r["call_oi_curr"]) + float(r["put_oi_curr"])
        direction  = "BULLISH" if net_delta > 0 else ("BEARISH" if net_delta < 0 else "NEUTRAL")
        strength   = min(abs(net_delta) / total_oi, 1.0) if total_oi > 0 else 0.0

        dom_strike = float(r["call_strike_OI"]) if direction == "BULLISH" else float(r["put_strike_OI"])
        spot       = float(r["spot_curr"])

        raw = {
            "snapshot_prev":   _safe_str(r["snapshot_prev"]),
            "spot_prev":       float(r["spot_prev"]),
            "spot_curr":       spot,
            "spot_chg_pct":    float(r["spot_chg_pct"]),
            "call_oi_prev":    int(r["call_oi_prev"]),
            "call_oi_curr":    int(r["call_oi_curr"]),
            "call_oi_delta":   int(r["call_oi_delta"]),
            "call_oi_pct_chg": _safe_ratio(r["call_oi_delta"], r["call_oi_prev"]),
            "put_oi_prev":     int(r["put_oi_prev"]),
            "put_oi_curr":     int(r["put_oi_curr"]),
            "put_oi_delta":    int(r["put_oi_delta"]),
            "put_oi_pct_chg":  _safe_ratio(r["put_oi_delta"], r["put_oi_prev"]),
            "net_delta":       int(net_delta),
        }

        rows.append({
            "snapshot_filename":      snapshot_filename,
            "signal_date":            signal_date_str,
            "ticker":                 _safe_str(r["ticker"]),
            "expiration_date":        _safe_str(r["expiration_date"]),
            "days_to_expiry":         _safe_int(r["days_to_expiry"]),
            "sector":                 _safe_str(r["sector"]),
            "industry":               _safe_str(r["industry"]),
            "signal_type":            "OI_DELTA",
            "signal_direction":       direction,
            "signal_strength":        round(strength, 6),
            "spot_price":             spot if spot else None,
            "dominant_strike":        dom_strike if dom_strike else None,
            "strike_distance_pct":    _pct_distance(dom_strike, spot),
            "oi_concentration_ratio": None,  # not meaningful for a delta signal
            "total_premium":          None,
            "raw_json":               json.dumps(raw),
        })

    return rows


# ── 4d  CHAIN IMBALANCE ──────────────────────────────────────────────────────

def extract_chain_imbalance_signals(
    snap_conn: sqlite3.Connection,
    snapshot_filename: str,
    signal_date: date,
) -> list[dict]:
    """
    One signal row per (ticker, expiration_date) in option_chain.
    Measures OTM premium imbalance + OI directional tilt.

    signal_direction  BULLISH if OTM call premium > OTM put premium, else BEARISH.
    signal_strength   OTM premium imbalance (0→1) + 0.15 alignment bonus if the
                      OI tilt agrees with the premium tilt.
    """
    df = pd.read_sql_query(
        """
        SELECT
            oc.ticker,  oc.expiration_date,
            oc.sector,  oc.industry,
            oc.spot_price,
            oc.call_OI_sum,  oc.put_OI_sum,
            oc.call_vol_sum, oc.put_vol_sum,
            oc.call_OI_OI,   oc.put_OI_OI,
            oc.call_strike_OI,  oc.put_strike_OI,
            oc.otm_call_premium_total,
            oc.otm_put_premium_total,
            oc.call_unusualness,
            oc.put_unusualness
        FROM option_chain oc
        """,
        snap_conn,
    )

    if df.empty:
        return []

    today = pd.Timestamp(signal_date)
    df["expiration_date_dt"] = pd.to_datetime(df["expiration_date"], errors="coerce")
    df["days_to_expiry"] = (df["expiration_date_dt"] - today).dt.days.clip(lower=0).fillna(0).astype(int)

    for c in ["spot_price", "call_OI_sum", "put_OI_sum",
              "call_vol_sum", "put_vol_sum",
              "call_OI_OI",  "put_OI_OI",
              "call_strike_OI", "put_strike_OI",
              "otm_call_premium_total", "otm_put_premium_total"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0)

    signal_date_str = signal_date.isoformat()
    rows = []

    for _, r in df.iterrows():
        otm_call  = float(r["otm_call_premium_total"])
        otm_put   = float(r["otm_put_premium_total"])
        otm_total = otm_call + otm_put

        # Skip tickers with negligible OTM premium — low-activity noise
        if otm_total < MIN_OTM_TOTAL_CHAIN_IMBALANCE:
            continue

        otm_imbalance = abs(otm_call - otm_put) / otm_total
        call_oi = float(r["call_OI_sum"])
        put_oi  = float(r["put_OI_sum"])
        total_oi = call_oi + put_oi
        oi_tilt = (call_oi - put_oi) / total_oi if total_oi > 0 else 0.0

        direction = (
            "BULLISH" if otm_call > otm_put
            else ("BEARISH" if otm_put > otm_call else "NEUTRAL")
        )

        # Bonus if OI tilt agrees with premium direction
        prem_sign = 1 if otm_call >= otm_put else -1
        oi_sign   = 1 if oi_tilt   >= 0       else -1
        alignment_bonus = 0.15 if prem_sign == oi_sign else 0.0
        strength = min(otm_imbalance + alignment_bonus, 1.0)

        dom_strike = float(r["call_strike_OI"]) if direction == "BULLISH" else float(r["put_strike_OI"])
        dom_oi     = float(r["call_OI_OI"])     if direction == "BULLISH" else float(r["put_OI_OI"])
        oi_sum     = call_oi if direction == "BULLISH" else put_oi

        raw = {
            "call_OI_sum":       int(call_oi),
            "put_OI_sum":        int(put_oi),
            "oi_tilt":           round(oi_tilt, 4),
            "call_vol_sum":      float(r["call_vol_sum"]),
            "put_vol_sum":       float(r["put_vol_sum"]),
            "otm_call_prem":     int(otm_call),
            "otm_put_prem":      int(otm_put),
            "otm_imbalance_pct": round(otm_imbalance * 100, 2),
            "call_unusualness":  _safe_str(r["call_unusualness"]),
            "put_unusualness":   _safe_str(r["put_unusualness"]),
        }

        rows.append({
            "snapshot_filename":      snapshot_filename,
            "signal_date":            signal_date_str,
            "ticker":                 _safe_str(r["ticker"]),
            "expiration_date":        _safe_str(r["expiration_date"]),
            "days_to_expiry":         _safe_int(r["days_to_expiry"]),
            "sector":                 _safe_str(r["sector"]),
            "industry":               _safe_str(r["industry"]),
            "signal_type":            "CHAIN_IMBALANCE",
            "signal_direction":       direction,
            "signal_strength":        round(strength, 6),
            "spot_price":             float(r["spot_price"]) if r["spot_price"] else None,
            "dominant_strike":        dom_strike if dom_strike else None,
            "strike_distance_pct":    _pct_distance(dom_strike, r["spot_price"]),
            "oi_concentration_ratio": _safe_ratio(dom_oi, oi_sum),
            "total_premium":          float(otm_total),
            "raw_json":               json.dumps(raw),
        })

    return rows


# ─────────────────────────────────────────────────────────────────────────────
#  SIGNAL CONFLUENCE
# ─────────────────────────────────────────────────────────────────────────────

def compute_signal_confluence(
    backtest_conn: sqlite3.Connection,
    snapshot_filename: str,
    signal_date: date,
) -> int:
    """
    Called after all signals for a snapshot are inserted.

    Groups by (ticker, expiration_date) and computes how many distinct signal
    TYPES fired and in which direction.  Writes one confluence row per group.

    Returns the number of confluence rows written.
    """
    df = pd.read_sql_query(
        """
        SELECT ticker, expiration_date, days_to_expiry, sector, industry,
               signal_type, signal_direction, signal_strength
        FROM signals
        WHERE snapshot_filename = ?
        """,
        backtest_conn,
        params=(snapshot_filename,),
    )

    if df.empty:
        return 0

    signal_date_str = signal_date.isoformat()
    rows: list[dict] = []

    for (ticker, expiry), grp in df.groupby(["ticker", "expiration_date"]):

        # ── Per-type dominant direction ──────────────────────────────────────
        # For types that can produce multiple rows (e.g. UNUSUAL_FLOW with both
        # a CALL and a PUT), pick the direction with more rows for that type.
        type_dirs: dict[str, str] = {}
        for sig_type, type_grp in grp.groupby("signal_type"):
            dir_counts = type_grp["signal_direction"].value_counts()
            type_dirs[sig_type] = str(dir_counts.index[0]) if not dir_counts.empty else "NEUTRAL"

        bullish_type_count = sum(1 for d in type_dirs.values() if d == "BULLISH")
        bearish_type_count = sum(1 for d in type_dirs.values() if d == "BEARISH")
        total_type_count   = len(type_dirs)

        # ── Consensus direction ──────────────────────────────────────────────
        if bullish_type_count == 0 and bearish_type_count == 0:
            consensus = "NEUTRAL"
            consensus_pct = 0.0
        elif bullish_type_count > bearish_type_count:
            consensus = "BULLISH"
            consensus_pct = round(bullish_type_count / total_type_count * 100, 1)
        elif bearish_type_count > bullish_type_count:
            consensus = "BEARISH"
            consensus_pct = round(bearish_type_count / total_type_count * 100, 1)
        else:
            consensus = "MIXED"
            consensus_pct = 50.0

        rows.append({
            "snapshot_filename":   snapshot_filename,
            "signal_date":         signal_date_str,
            "ticker":              ticker,
            "expiration_date":     expiry,
            "days_to_expiry":      _safe_int(grp["days_to_expiry"].iloc[0]),
            "sector":              _safe_str(grp["sector"].iloc[0]),
            "industry":            _safe_str(grp["industry"].iloc[0]),
            "total_type_count":    total_type_count,
            "bullish_type_count":  bullish_type_count,
            "bearish_type_count":  bearish_type_count,
            "has_market_structure": int("MARKET_STRUCTURE" in type_dirs),
            "has_unusual_flow":     int("UNUSUAL_FLOW"     in type_dirs),
            "has_oi_delta":         int("OI_DELTA"         in type_dirs),
            "has_chain_imbalance":  int("CHAIN_IMBALANCE"  in type_dirs),
            "market_structure_dir": type_dirs.get("MARKET_STRUCTURE"),
            "unusual_flow_dir":     type_dirs.get("UNUSUAL_FLOW"),
            "oi_delta_dir":         type_dirs.get("OI_DELTA"),
            "chain_imbalance_dir":  type_dirs.get("CHAIN_IMBALANCE"),
            "consensus_direction":  consensus,
            "consensus_pct":        consensus_pct,
            "avg_signal_strength":  round(float(grp["signal_strength"].mean()), 4),
        })

    if rows:
        backtest_conn.executemany(
            """
            INSERT OR REPLACE INTO signal_confluence (
                snapshot_filename,   signal_date,          ticker,
                expiration_date,     days_to_expiry,       sector,
                industry,            total_type_count,     bullish_type_count,
                bearish_type_count,  has_market_structure, has_unusual_flow,
                has_oi_delta,        has_chain_imbalance,  market_structure_dir,
                unusual_flow_dir,    oi_delta_dir,         chain_imbalance_dir,
                consensus_direction, consensus_pct,        avg_signal_strength
            ) VALUES (
                :snapshot_filename,   :signal_date,          :ticker,
                :expiration_date,     :days_to_expiry,       :sector,
                :industry,            :total_type_count,     :bullish_type_count,
                :bearish_type_count,  :has_market_structure, :has_unusual_flow,
                :has_oi_delta,        :has_chain_imbalance,  :market_structure_dir,
                :unusual_flow_dir,    :oi_delta_dir,         :chain_imbalance_dir,
                :consensus_direction, :consensus_pct,        :avg_signal_strength
            )
            """,
            rows,
        )
        backtest_conn.commit()

    return len(rows)


# ─────────────────────────────────────────────────────────────────────────────
#  SIGNAL INSERTION
# ─────────────────────────────────────────────────────────────────────────────

def insert_signals(conn: sqlite3.Connection, rows: list[dict]) -> None:
    conn.executemany(
        """
        INSERT INTO signals (
            snapshot_filename,  signal_date,        ticker,
            expiration_date,    days_to_expiry,     sector,
            industry,           signal_type,        signal_direction,
            signal_strength,    spot_price,         dominant_strike,
            strike_distance_pct, oi_concentration_ratio,
            total_premium,      raw_json
        ) VALUES (
            :snapshot_filename, :signal_date,       :ticker,
            :expiration_date,   :days_to_expiry,    :sector,
            :industry,          :signal_type,       :signal_direction,
            :signal_strength,   :spot_price,        :dominant_strike,
            :strike_distance_pct, :oi_concentration_ratio,
            :total_premium,     :raw_json
        )
        """,
        rows,
    )
    conn.commit()


# ─────────────────────────────────────────────────────────────────────────────
#  PHASE 5 — OUTCOME ATTACHMENT  (runs every invocation)
# ─────────────────────────────────────────────────────────────────────────────

def attach_outcomes(
    backtest_conn: sqlite3.Connection,
    ohlcv_conn: sqlite3.Connection,
) -> None:
    """
    Scan all signals that don't yet have a fully resolved outcome set.
    For each pending (signal_id, horizon) pair, attempt to fill it from OHLCV.

    Safe to call repeatedly — UNIQUE (signal_id, horizon) prevents duplicates
    and already-correct outcomes are never touched.

    A signal is considered fully resolved once its 'at_expiry' horizon is filled.
    Shorter horizons that were pending (future data) are backfilled on later runs.
    """
    # Fetch signals that are still missing at least one outcome
    pending_df = pd.read_sql_query(
        """
        SELECT s.id, s.ticker, s.signal_date,
               s.expiration_date, s.signal_direction, s.spot_price
        FROM signals s
        WHERE s.id NOT IN (
            SELECT signal_id FROM outcomes
            WHERE horizon = 'at_expiry' AND direction_correct IS NOT NULL
        )
        ORDER BY s.signal_date
        """,
        backtest_conn,
    )

    if pending_df.empty:
        log.info("Outcome attachment: nothing pending.")
        return

    tickers = pending_df["ticker"].unique().tolist()
    log.info(
        f"Outcome attachment: {len(pending_df)} pending signals "
        f"across {len(tickers)} tickers."
    )

    resolved_count  = 0
    resolved_today  = date.today().isoformat()

    for ticker in tickers:
        ohlcv_df = get_ticker_ohlcv(ohlcv_conn, ticker)
        if ohlcv_df.empty:
            continue  # missing OHLCV was already logged at extraction time

        trading_dates = ohlcv_df["date"].tolist()
        close_map     = dict(zip(ohlcv_df["date"], ohlcv_df["close"]))

        ticker_signals = pending_df[pending_df["ticker"] == ticker]

        for _, sig in ticker_signals.iterrows():
            signal_id   = int(sig["id"])
            signal_date = sig["signal_date"]
            expiry_date = sig["expiration_date"]
            direction   = sig["signal_direction"]
            spot_sig    = sig["spot_price"]

            # Which horizons are already stored for this signal?
            existing = {
                r[0]
                for r in backtest_conn.execute(
                    "SELECT horizon FROM outcomes WHERE signal_id = ?",
                    (signal_id,),
                ).fetchall()
            }

            new_rows: list[tuple] = []

            # ── Numeric horizons ─────────────────────────────────────────────
            for n in OUTCOME_HORIZONS:
                key = f"{n}d"
                if key in existing:
                    continue
                spot_h = get_forward_close(trading_dates, close_map, signal_date, n)
                if spot_h is None:
                    continue  # Data not yet available — will retry on next run

                ret = round((spot_h / spot_sig - 1.0) * 100, 4) if spot_sig else None
                correct = _direction_correct(direction, ret)
                new_rows.append(
                    (signal_id, key, spot_sig, spot_h, ret, correct, resolved_today)
                )

            # ── at_expiry ────────────────────────────────────────────────────
            if "at_expiry" not in existing:
                spot_exp = get_expiry_close(trading_dates, close_map, expiry_date)
                if spot_exp is not None:
                    ret = round((spot_exp / spot_sig - 1.0) * 100, 4) if spot_sig else None
                    correct = _direction_correct(direction, ret)
                    new_rows.append(
                        (signal_id, "at_expiry", spot_sig, spot_exp, ret, correct, resolved_today)
                    )

            if new_rows:
                backtest_conn.executemany(
                    """
                    INSERT OR IGNORE INTO outcomes
                        (signal_id, horizon, spot_at_signal, spot_at_horizon,
                         price_return_pct, direction_correct, resolved_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    new_rows,
                )
                resolved_count += len(new_rows)

    backtest_conn.commit()
    log.info(f"Outcome attachment: resolved {resolved_count} new outcome rows.")


def _direction_correct(direction: str, ret_pct: Optional[float]) -> Optional[int]:
    """1 if direction matched the price move, 0 if wrong, None if undetermined."""
    if ret_pct is None or direction not in ("BULLISH", "BEARISH"):
        return None
    if direction == "BULLISH":
        return 1 if ret_pct > 0 else 0
    return 1 if ret_pct < 0 else 0


# ─────────────────────────────────────────────────────────────────────────────
#  MISSING OHLCV LOGGER
# ─────────────────────────────────────────────────────────────────────────────

def log_missing_ohlcv(
    backtest_conn: sqlite3.Connection,
    ohlcv_conn: sqlite3.Connection,
    tickers: list[str],
    signal_date_str: str,
) -> None:
    """
    Check each ticker against OHLCV.db.  Tickers with zero rows are
    upserted into missing_ohlcv_log — no console output, silently tracked.
    """
    for ticker in tickers:
        count = ohlcv_conn.execute(
            "SELECT COUNT(*) FROM ohlcv WHERE symbol = ?", (ticker,)
        ).fetchone()[0]
        if count == 0:
            backtest_conn.execute(
                """
                INSERT INTO missing_ohlcv_log
                    (ticker, first_seen_date, last_seen_date, snapshot_count)
                VALUES (?, ?, ?, 1)
                ON CONFLICT(ticker) DO UPDATE SET
                    last_seen_date = excluded.last_seen_date,
                    snapshot_count = snapshot_count + 1
                """,
                (ticker, signal_date_str, signal_date_str),
            )
    backtest_conn.commit()


# ─────────────────────────────────────────────────────────────────────────────
#  SUMMARY
# ─────────────────────────────────────────────────────────────────────────────

def print_summary(conn: sqlite3.Connection) -> None:
    """Print a concise run summary to the log."""
    sep = "=" * 62

    log.info(sep)
    log.info("  BACKTEST DATABASE SUMMARY")
    log.info(sep)

    snap_count = conn.execute(
        "SELECT COUNT(*) FROM processed_snapshots"
    ).fetchone()[0]
    sig_count  = conn.execute(
        "SELECT COUNT(*) FROM signals"
    ).fetchone()[0]
    out_count  = conn.execute(
        "SELECT COUNT(*) FROM outcomes WHERE direction_correct IS NOT NULL"
    ).fetchone()[0]
    miss_count = conn.execute(
        "SELECT COUNT(*) FROM missing_ohlcv_log"
    ).fetchone()[0]
    conf_count = conn.execute(
        "SELECT COUNT(*) FROM signal_confluence"
    ).fetchone()[0]

    log.info(f"  Snapshots processed   : {snap_count:>8,}")
    log.info(f"  Total signals         : {sig_count:>8,}")
    log.info(f"  Confluence rows       : {conf_count:>8,}")
    log.info(f"  Resolved outcomes     : {out_count:>8,}")
    log.info(f"  Missing OHLCV tickers : {miss_count:>8,}")
    log.info("")

    # Per-type signal breakdown
    type_rows = conn.execute(
        """
        SELECT signal_type, signal_direction, COUNT(*)
        FROM signals
        GROUP BY signal_type, signal_direction
        ORDER BY signal_type, signal_direction
        """
    ).fetchall()
    if type_rows:
        log.info(f"  {'Signal Type':<25} {'Direction':<10} {'Count':>8}")
        log.info(f"  {'-'*25} {'-'*10} {'-'*8}")
        for st, sd, cnt in type_rows:
            log.info(f"  {st:<25} {(sd or 'N/A'):<10} {cnt:>8,}")
        log.info("")

    # Directional accuracy where we have ≥10 resolved outcomes
    acc_rows = conn.execute(
        """
        SELECT s.signal_type, o.horizon,
               COUNT(*)                                AS n,
               ROUND(AVG(o.direction_correct)*100, 1)  AS acc_pct
        FROM outcomes o
        JOIN signals s ON o.signal_id = s.id
        WHERE o.direction_correct IS NOT NULL
          AND s.signal_direction IN ('BULLISH','BEARISH')
        GROUP BY s.signal_type, o.horizon
        HAVING n >= 10
        ORDER BY s.signal_type,
                 CASE o.horizon
                   WHEN '1d'       THEN 1
                   WHEN '3d'       THEN 3
                   WHEN '5d'       THEN 5
                   WHEN '10d'      THEN 10
                   WHEN '30d'      THEN 30
                   WHEN 'at_expiry' THEN 999
                   ELSE 0
                 END
        """
    ).fetchall()

    if acc_rows:
        log.info(f"  Direction accuracy (min 10 samples):")
        log.info(f"  {'Signal Type':<25} {'Horizon':<12} {'N':>6}  {'Accuracy':>9}")
        log.info(f"  {'-'*25} {'-'*12} {'-'*6}  {'-'*9}")
        for st, hz, n, acc in acc_rows:
            log.info(f"  {st:<25} {hz:<12} {n:>6}  {acc:>8.1f}%")
        log.info("")
    else:
        log.info("  No resolved outcomes with ≥10 samples yet.")
        log.info("")

    log.info(sep)


# ─────────────────────────────────────────────────────────────────────────────
#  MAIN
# ─────────────────────────────────────────────────────────────────────────────

def main() -> None:
    log.info("backtest_analysis.py — starting")

    # ── Validate paths ───────────────────────────────────────────────────────
    if not BACKUPS_DIR.exists():
        log.error(f"Backups directory not found: {BACKUPS_DIR}")
        return
    if not OHLCV_DB_PATH.exists():
        log.error(f"OHLCV database not found: {OHLCV_DB_PATH}")
        return

    # ── Open connections ─────────────────────────────────────────────────────
    backtest_conn = sqlite3.connect(str(BACKTEST_DB_PATH))
    backtest_conn.execute("PRAGMA journal_mode=WAL")
    backtest_conn.execute("PRAGMA foreign_keys=ON")
    init_backtest_db(backtest_conn)

    ohlcv_conn = sqlite3.connect(str(OHLCV_DB_PATH))

    # ── Discover snapshots ───────────────────────────────────────────────────
    all_snapshots = discover_snapshots(BACKUPS_DIR)
    if not all_snapshots:
        log.warning(f"No snapshot .db files found in {BACKUPS_DIR}")
        print_summary(backtest_conn)
        backtest_conn.close()
        ohlcv_conn.close()
        return

    processed = get_processed_filenames(backtest_conn)
    pending   = [(d, p, fn) for d, p, fn in all_snapshots if fn not in processed]

    log.info(
        f"Snapshots: {len(all_snapshots)} found, "
        f"{len(processed)} already processed, "
        f"{len(pending)} to process now."
    )

    # ── Process each new snapshot ────────────────────────────────────────────
    for snap_date, snap_path, snap_filename in pending:
        log.info(f"── {snap_filename}  ({snap_date})")
        try:
            snap_conn = sqlite3.connect(str(snap_path))
        except Exception as e:
            log.error(f"   Cannot open snapshot: {e}")
            continue

        try:
            ms  = extract_market_structure_signals(snap_conn, snap_filename, snap_date)
            uv  = extract_unusual_flow_signals(snap_conn, snap_filename, snap_date)
            oid = extract_oi_delta_signals(snap_conn, snap_filename, snap_date)
            ci  = extract_chain_imbalance_signals(snap_conn, snap_filename, snap_date)

            all_signals = ms + uv + oid + ci
            log.info(
                f"   Signals → MS:{len(ms)}  UV:{len(uv)}  "
                f"OID:{len(oid)}  CI:{len(ci)}  "
                f"Total:{len(all_signals)}"
            )

            # Log any tickers with no OHLCV coverage (silently into DB)
            unique_tickers = list({s["ticker"] for s in all_signals})
            log_missing_ohlcv(
                backtest_conn, ohlcv_conn, unique_tickers, snap_date.isoformat()
            )

            if all_signals:
                insert_signals(backtest_conn, all_signals)

            conf_rows = compute_signal_confluence(backtest_conn, snap_filename, snap_date)
            log.info(f"   Confluence rows: {conf_rows}")

            mark_processed(backtest_conn, snap_filename, len(all_signals))

        except Exception as e:
            log.error(f"   Error processing {snap_filename}: {e}", exc_info=True)
        finally:
            snap_conn.close()

    # ── Attach outcomes (runs every invocation to backfill new OHLCV data) ───
    log.info("Running outcome attachment pass …")
    attach_outcomes(backtest_conn, ohlcv_conn)

    # ── Summary ──────────────────────────────────────────────────────────────
    print_summary(backtest_conn)

    backtest_conn.close()
    ohlcv_conn.close()
    log.info("backtest_analysis.py — done")


if __name__ == "__main__":
    main()