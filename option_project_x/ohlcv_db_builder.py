"""
ohlcv_db_builder_v2.py
----------------------
Builds OHLCV_v2.db from tickers.json.

WHAT CHANGED FROM v1, AND WHY
=============================

1. RAW PRICES, NOT ADJUSTED  (the important one)
   v1 stored auto_adjust=True prices. Adjusted prices are retroactive: every
   dividend lowers the correct adjusted value of EVERY prior date. But v1's
   incremental update only rewrote the last two days, so rows kept whatever
   adjustment was current on the day they happened to be written.

   The result was a table holding rows adjusted at many different points in
   time, which are not mutually comparable. A step discontinuity sat wherever
   old-written rows met recently-written ones, and it drifted forward with
   every run. For a 2% yielder the error compounds at roughly 0.5% per
   quarter against rows written before it.

   v2 stores RAW open/high/low/close/volume plus the dividend and split that
   occurred on each date. Raw prices are never revised, so incremental
   updates are genuinely append-only and correct forever. Adjustment is
   computed at READ time by adjusted_frame() below, from the stored actions.

   This also fixes the units problem for the options pages: option strikes
   are quoted in real traded prices, so comparing a strike to an adjusted
   close was wrong for every dividend payer. `close` is now the real price.

2. PARTIAL BARS ARE TRACKED, NOT GUESSED
   v1 overlapped one day and hoped. It also skipped any symbol whose stored
   date was already today (`if last >= today: continue`), so a partial bar
   written at 10am survived a 6pm re-run on the same day and was only fixed
   the following morning.

   v2 stores is_final per row. A bar is final once its own session has
   closed (16:15 ET, buffered). Provisional rows are refetched on every
   subsequent run until they go final, so running mid-session, twice a day,
   or at 3am all converge to the same correct data.

3. A FAILED BATCH NO LONGER BLACKLISTS 50 SYMBOLS
   v1's fetch_batch returned {} on ANY exception, and the caller then marked
   every symbol in the batch as permanently failed. One timeout during a
   full-history run could bury 50 tickers with nothing to ever retry them.

   v2's fetch_batch returns (results, call_ok). Symbols are only recorded as
   failed when the call itself succeeded and that symbol returned nothing.

4. FAILURES EXPIRE
   failed_tickers now carries attempts and last_attempt. Anything older than
   RETRY_FAILED_AFTER_DAYS is retried automatically. A genuinely dead ticker
   costs one request a month; a live one that hit a transient error comes
   back on its own.

5. BACKOFF FIXED
   v1 slept only when a batch SUCCEEDED (`if data: time.sleep(...)`), so a
   rate-limited batch -- which returns nothing -- was followed immediately by
   another request. v2 always sleeps, and sleeps longer after a failure.

6. INDEXES
   Dropped idx_symbol: PRIMARY KEY (symbol, date) already indexes symbol as
   its leading column, so it was pure duplication. Added idx_date, because
   every cross-sectional backtest query is "all symbols on date X".

MIGRATION
=========
Writes to a NEW file so the existing OHLCV.db is untouched. To compare once
both exist:

    ATTACH 'OHLCV.db'    AS v1;
    ATTACH 'OHLCV_v2.db' AS v2;
    SELECT v1.symbol, v1.date, v1.close AS adj_v1, v2.close AS raw_v2,
           v2.close / v1.close AS ratio
      FROM v1.ohlcv v1 JOIN v2.ohlcv v2
        ON v1.symbol = v2.symbol AND v1.date = v2.date
     WHERE v1.symbol = 'KO' ORDER BY v1.date;

For a dividend payer the ratio should climb smoothly backwards in time. Any
sharp step in it marks a point where v1's adjustment drifted.

USAGE
=====
    python ohlcv_db_builder_v2.py                  # incremental
    python ohlcv_db_builder_v2.py --rebuild        # full history, from scratch
    python ohlcv_db_builder_v2.py --refetch-days 5 # force-refresh recent tail
    python ohlcv_db_builder_v2.py --retry-failed   # retry every failed symbol now
    python ohlcv_db_builder_v2.py --db other.db

Requirements: pip install yfinance pandas ; Python 3.10+
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import sys
import time
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

if sys.version_info < (3, 10):
    sys.exit(f"Python 3.10+ required; running {sys.version}")

# ── Config ────────────────────────────────────────────────────────────────────
TICKERS_FILE            = Path("tickers.json")
DEFAULT_DB              = Path("OHLCV_v2.db")
BATCH_SIZE              = 50
REQUEST_DELAY           = 1.0     # seconds between batches
FAILURE_DELAY           = 5.0     # seconds after a batch that returned nothing
HISTORY_START           = "1990-01-01"
RETRY_FAILED_AFTER_DAYS = 30
MARKET_TZ               = ZoneInfo("America/New_York")
# 16:15 rather than 16:00 -- Yahoo's daily bar can lag the bell by a few
# minutes, and a bar marked final while still settling is the exact failure
# this column exists to prevent.
SESSION_CLOSE           = dtime(16, 15)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


# ── Finality ──────────────────────────────────────────────────────────────────
def is_final(bar_date: date, now_et: datetime) -> bool:
    """
    Is this daily bar settled?

    A bar for a past date is always final. Today's bar is final only once the
    session has closed. This is what makes a mid-session run safe: the row is
    still written (so the data is there if you want it), but flagged
    provisional, and the next run refetches it.
    """
    today = now_et.date()
    if bar_date < today:
        return True
    if bar_date > today:
        return False
    return now_et.time() >= SESSION_CLOSE


# ── Schema ────────────────────────────────────────────────────────────────────
def init_db(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS ohlcv (
            symbol     TEXT    NOT NULL,
            date       TEXT    NOT NULL,          -- ISO-8601 YYYY-MM-DD
            open       REAL,                      -- RAW, as traded
            high       REAL,
            low        REAL,
            close      REAL,
            volume     INTEGER,
            dividend   REAL    NOT NULL DEFAULT 0,  -- cash amount on this ex-date
            split      REAL    NOT NULL DEFAULT 0,  -- ratio, e.g. 4.0 for 4:1; 0 = none
            is_final   INTEGER NOT NULL DEFAULT 0,  -- 0 = session still open when fetched
            fetched_at TEXT,
            PRIMARY KEY (symbol, date)
        )
    """)
    # PRIMARY KEY (symbol, date) already indexes symbol as its leading column,
    # so v1's separate idx_symbol was redundant and is not recreated here.
    conn.execute("CREATE INDEX IF NOT EXISTS idx_date ON ohlcv (date)")
    # Partial index: the provisional set is tiny, and this is queried every run.
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_provisional ON ohlcv (symbol, date) "
        "WHERE is_final = 0"
    )

    conn.execute("""
        CREATE TABLE IF NOT EXISTS failed_tickers (
            symbol       TEXT PRIMARY KEY,
            reason       TEXT,
            first_seen   TEXT,
            last_attempt TEXT,
            attempts     INTEGER NOT NULL DEFAULT 1
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS ticker_metadata (
            symbol       TEXT PRIMARY KEY,
            sector       TEXT,
            industry     TEXT,
            full_name    TEXT,
            last_updated TEXT
        )
    """)
    conn.commit()


# ── Read-time adjustment ──────────────────────────────────────────────────────
def adjusted_frame(df: pd.DataFrame) -> pd.DataFrame:
    """
    Turn stored RAW rows into a split- and dividend-adjusted frame.

    This is the counterpart to storing raw prices: the adjustment is derived
    on demand from the actions in the same rows, so it is always current and
    never drifts. Pass a frame for ONE symbol, sorted by date ascending, with
    columns open/high/low/close/volume/dividend/split.

    Back-adjustment convention (same as yfinance's auto_adjust): the most
    recent bar keeps its raw price, and earlier bars are scaled down so that
    returns across an action are continuous.

      split  ratio R on date D -> prices before D divided by R, volume x R
      cash dividend A on ex-date D -> prices before D multiplied by
                                      (1 - A / close_on_day_before_D)

    Adds adj_open / adj_high / adj_low / adj_close / adj_volume. Raw columns
    are left untouched, so a caller that needs real traded prices (comparing
    against an option strike, say) still has them.
    """
    if df is None or df.empty:
        return df

    out = df.sort_values("date").reset_index(drop=True).copy()
    close = pd.to_numeric(out["close"], errors="coerce")
    div = pd.to_numeric(out.get("dividend", 0), errors="coerce").fillna(0.0)
    split = pd.to_numeric(out.get("split", 0), errors="coerce").fillna(0.0)

    prev_close = close.shift(1)

    # Per-bar factor: what every price BEFORE this bar must be multiplied by.
    split_ratio = split.where(split > 0, 1.0)
    # prev_close is NaN on the first row and could be 0 on a bad row; either
    # way the dividend factor for that bar is simply 1.0.
    div_factor = 1.0 - (div / prev_close.replace(0, pd.NA))
    div_factor = (div_factor.replace([float("inf"), float("-inf")], 1.0)
                            .fillna(1.0).clip(lower=0.0001))
    factor = (1.0 / split_ratio) * div_factor

    # Cumulative product of every factor STRICTLY AFTER each row, walked
    # backwards so the last bar ends at 1.0 and stays raw.
    cum = factor[::-1].shift(1).fillna(1.0).cumprod()[::-1]

    for col in ("open", "high", "low", "close"):
        if col in out.columns:
            out[f"adj_{col}"] = pd.to_numeric(out[col], errors="coerce") * cum
    if "volume" in out.columns:
        # Volume moves the other way on splits, and dividends do not touch it.
        vol_cum = (1.0 / split_ratio)[::-1].shift(1).fillna(1.0).cumprod()[::-1]
        out["adj_volume"] = pd.to_numeric(out["volume"], errors="coerce") / vol_cum

    return out


def load_adjusted(conn: sqlite3.Connection, symbol: str) -> pd.DataFrame:
    """Convenience: read one symbol and return it adjusted."""
    df = pd.read_sql_query(
        "SELECT * FROM ohlcv WHERE symbol = ? ORDER BY date",
        conn, params=[symbol.upper()],
    )
    return adjusted_frame(df)


# ── Failure tracking ──────────────────────────────────────────────────────────
def get_skippable_failures(conn: sqlite3.Connection, retry_all: bool = False) -> set[str]:
    """
    Symbols to skip this run.

    Unlike v1, this is not permanent. A failure older than
    RETRY_FAILED_AFTER_DAYS is retried, so a ticker buried by a transient
    error resurfaces on its own instead of silently vanishing forever.
    """
    if retry_all:
        return set()
    cutoff = str(date.today() - timedelta(days=RETRY_FAILED_AFTER_DAYS))
    rows = conn.execute(
        "SELECT symbol FROM failed_tickers WHERE COALESCE(last_attempt, first_seen) > ?",
        (cutoff,),
    ).fetchall()
    return {r[0] for r in rows}


def mark_failed(conn: sqlite3.Connection, symbol: str, reason: str) -> None:
    today = str(date.today())
    conn.execute("""
        INSERT INTO failed_tickers (symbol, reason, first_seen, last_attempt, attempts)
        VALUES (?,?,?,?,1)
        ON CONFLICT(symbol) DO UPDATE SET
            reason       = excluded.reason,
            last_attempt = excluded.last_attempt,
            attempts     = failed_tickers.attempts + 1
    """, (symbol, reason, today, today))


def clear_failure(conn: sqlite3.Connection, symbol: str) -> None:
    """A symbol that returns data is no longer failing."""
    conn.execute("DELETE FROM failed_tickers WHERE symbol = ?", (symbol,))


# ── Coercion ──────────────────────────────────────────────────────────────────
def _num(v):
    try:
        f = float(v)
        return None if f != f else f
    except (TypeError, ValueError):
        return None


def _int(v):
    f = _num(v)
    return None if f is None else int(f)


def _num0(v) -> float:
    f = _num(v)
    return 0.0 if f is None else f


# ── Writing ───────────────────────────────────────────────────────────────────
def upsert_df(conn: sqlite3.Connection, symbol: str, df: pd.DataFrame,
              now_et: datetime) -> tuple[int, int]:
    """
    Insert-or-replace rows. Returns (rows_written, provisional_count).

    Commits are the caller's job -- v1 committed per symbol, which meant ~1,800
    fsyncs per run.
    """
    if df is None or df.empty:
        return 0, 0

    if isinstance(df.columns, pd.MultiIndex):
        df = df.copy()
        df.columns = df.columns.get_level_values(0)
    df = df.copy()
    df.columns = [str(c).strip().title() for c in df.columns]

    required = {"Open", "High", "Low", "Close", "Volume"}
    missing = required - set(df.columns)
    if missing:
        log.warning("%-10s  skipping - columns missing after normalise: %s", symbol, missing)
        return 0, 0

    stamp = now_et.isoformat(timespec="seconds")
    rows, provisional = [], 0

    for ts, row in df.iterrows():
        try:
            bar_date = ts.date()
        except AttributeError:
            continue
        final = is_final(bar_date, now_et)
        if not final:
            provisional += 1
        rows.append((
            symbol,
            str(bar_date),
            _num(row.get("Open")),
            _num(row.get("High")),
            _num(row.get("Low")),
            _num(row.get("Close")),
            _int(row.get("Volume")),
            _num0(row.get("Dividends")),
            _num0(row.get("Stock Splits")),
            1 if final else 0,
            stamp,
        ))

    if not rows:
        return 0, 0

    conn.executemany("""
        INSERT OR REPLACE INTO ohlcv
            (symbol, date, open, high, low, close, volume,
             dividend, split, is_final, fetched_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)
    """, rows)
    return len(rows), provisional


# ── tickers.json ──────────────────────────────────────────────────────────────
def load_ticker_directory(path: Path) -> dict[str, dict]:
    """
    Walk sector -> industry -> [{symbol, full_name}] once.

    NOTE: this assumes exactly two levels of dict nesting before the ticker
    list, which matches the current tickers.json. A third level would be
    silently mislabelled.
    """
    if not path.exists():
        sys.exit(f"ERROR: tickers file not found: {path.resolve()}")

    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    directory: dict[str, dict] = {}

    def _walk(node, sector=None, industry=None):
        if isinstance(node, dict):
            for key, value in node.items():
                next_sector = key if sector is None else sector
                next_industry = key if sector is not None else industry
                _walk(value, sector=next_sector, industry=next_industry)
        elif isinstance(node, list):
            for item in node:
                if isinstance(item, dict) and "symbol" in item:
                    sym = item["symbol"].strip().lstrip("$").upper()
                    if sym:
                        directory[sym] = {
                            "sector": sector,
                            "industry": industry,
                            "full_name": item.get("full_name"),
                        }
                else:
                    _walk(item, sector=sector, industry=industry)

    _walk(data)
    return directory


def upsert_ticker_metadata(conn: sqlite3.Connection, directory: dict[str, dict]) -> int:
    if not directory:
        return 0
    today = str(date.today())
    conn.executemany(
        "INSERT OR REPLACE INTO ticker_metadata "
        "(symbol, sector, industry, full_name, last_updated) VALUES (?,?,?,?,?)",
        [(s, m["sector"], m["industry"], m["full_name"], today)
         for s, m in directory.items()],
    )
    conn.commit()
    return len(directory)


# ── Fetch ─────────────────────────────────────────────────────────────────────
def fetch_batch(symbols: list[str], **kwargs) -> tuple[dict[str, pd.DataFrame], bool]:
    """
    Returns (results, call_ok).

    call_ok distinguishes "the request itself blew up" from "the request
    worked and these particular symbols had nothing". v1 conflated the two,
    so one timeout permanently blacklisted every symbol in the batch.
    """
    if not symbols:
        return {}, True

    try:
        dl = yf.download(
            tickers=symbols,
            progress=False,
            auto_adjust=False,   # RAW prices -- see module docstring
            actions=True,        # Dividends + Stock Splits columns
            group_by="column",
            threads=True,
            **kwargs,
        )
    except Exception as exc:
        log.error("yf.download() failed for a batch of %d: %s", len(symbols), exc)
        return {}, False

    if dl is None or dl.empty:
        # Ambiguous: could be a silent throttle or genuinely no data. Treat as
        # a call failure so nothing gets blacklisted on it.
        return {}, False

    results: dict[str, pd.DataFrame] = {}

    if len(symbols) == 1:
        results[symbols[0]] = dl
    else:
        for sym in symbols:
            try:
                sub = dl.xs(sym, axis=1, level=1, drop_level=True).dropna(how="all")
                if not sub.empty:
                    results[sym] = sub
            except KeyError:
                pass

    return results, True


# ── Main ──────────────────────────────────────────────────────────────────────
def compute_start_dates(conn: sqlite3.Connection, symbols: list[str],
                        refetch_days: int) -> tuple[list[str], dict[str, str]]:
    """
    Split symbols into (needs_full_history, {symbol: incremental_start_date}).

    The incremental start is the EARLIEST of:
      - the oldest provisional row (so partial bars get corrected), and
      - the day after the newest final row.

    With raw prices there is no adjustment drift to patch over, so no blanket
    overlap is needed -- is_final does the work precisely instead.
    """
    finals = dict(conn.execute(
        "SELECT symbol, MAX(date) FROM ohlcv WHERE is_final = 1 GROUP BY symbol"
    ).fetchall())
    provisionals = dict(conn.execute(
        "SELECT symbol, MIN(date) FROM ohlcv WHERE is_final = 0 GROUP BY symbol"
    ).fetchall())

    need_full, starts = [], {}
    for sym in symbols:
        last_final = finals.get(sym)
        first_prov = provisionals.get(sym)

        if last_final is None and first_prov is None:
            need_full.append(sym)
            continue

        candidates = []
        if first_prov:
            candidates.append(first_prov)
        if last_final:
            candidates.append(str(date.fromisoformat(last_final) + timedelta(days=1)))
        start = min(candidates)

        if refetch_days > 0:
            forced = str(date.today() - timedelta(days=refetch_days))
            start = min(start, forced)

        if date.fromisoformat(start) <= date.today():
            starts[sym] = start

    return need_full, starts


def run_batches(conn, label, groups, now_et, fetch_kwargs_for):
    """Shared batch loop for both the full-history and incremental passes."""
    total, provisional_total = 0, 0

    for group_key, syms in groups:
        n_batches = -(-len(syms) // BATCH_SIZE)
        for bi, i in enumerate(range(0, len(syms), BATCH_SIZE), start=1):
            batch = syms[i:i + BATCH_SIZE]
            log.info("%s  %s  batch %d/%d  (size %d)",
                     label, group_key, bi, n_batches, len(batch))

            data, call_ok = fetch_batch(batch, **fetch_kwargs_for(group_key))

            if not call_ok:
                # The request failed -- say nothing about these symbols.
                log.warning("  batch call failed; %d symbols left untouched "
                            "for retry next run", len(batch))
                time.sleep(FAILURE_DELAY)
                continue

            for sym in set(batch) - set(data):
                if label == "full-history":
                    log.warning("%-10s  no data on full history - recording failure", sym)
                    mark_failed(conn, sym, "no data on full-history fetch")
                else:
                    log.debug("%-10s  no new rows from %s", sym, group_key)

            for sym, df in data.items():
                n, prov = upsert_df(conn, sym, df, now_et)
                total += n
                provisional_total += prov
                if n:
                    clear_failure(conn, sym)

            conn.commit()          # once per batch, not once per symbol
            time.sleep(REQUEST_DELAY)

    return total, provisional_total


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[2])
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--tickers", type=Path, default=TICKERS_FILE)
    ap.add_argument("--rebuild", action="store_true",
                    help="refetch full history for every symbol")
    ap.add_argument("--refetch-days", type=int, default=0,
                    help="force-refresh at least this many trailing days")
    ap.add_argument("--retry-failed", action="store_true",
                    help="ignore the failure cooldown and retry everything")
    args = ap.parse_args()

    now_et = datetime.now(MARKET_TZ)
    log.info("Run start %s  (session %s)", now_et.isoformat(timespec="seconds"),
             "CLOSED" if now_et.time() >= SESSION_CLOSE else "OPEN -> today's bars will be provisional")

    directory = load_ticker_directory(args.tickers)
    symbols = sorted(directory)
    log.info("Loaded %d symbols from %s", len(symbols), args.tickers)

    with sqlite3.connect(args.db) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        init_db(conn)
        log.info("ticker_metadata refreshed for %d symbols",
                 upsert_ticker_metadata(conn, directory))

        skip = get_skippable_failures(conn, retry_all=args.retry_failed)
        if skip:
            symbols = [s for s in symbols if s not in skip]
            log.info("Skipping %d symbols in failure cooldown (<%dd); %d remain",
                     len(skip), RETRY_FAILED_AFTER_DAYS, len(symbols))

        if args.rebuild:
            need_full, starts = symbols, {}
        else:
            need_full, starts = compute_start_dates(conn, symbols, args.refetch_days)

        n_prov = conn.execute(
            "SELECT COUNT(*) FROM ohlcv WHERE is_final = 0"
        ).fetchone()[0]
        log.info("%d full-history, %d incremental, %d provisional rows pending",
                 len(need_full), len(starts), n_prov)

        total = prov_total = 0

        if need_full:
            t, p = run_batches(conn, "full-history",
                               [("from " + HISTORY_START, need_full)], now_et,
                               lambda _: {"start": HISTORY_START})
            total += t
            prov_total += p

        if starts:
            by_start: dict[str, list[str]] = {}
            for sym, s in starts.items():
                by_start.setdefault(s, []).append(sym)
            t, p = run_batches(conn, "incremental",
                               sorted(by_start.items()), now_et,
                               lambda k: {"start": k})
            total += t
            prov_total += p

        conn.commit()
        still_prov = conn.execute(
            "SELECT COUNT(*) FROM ohlcv WHERE is_final = 0"
        ).fetchone()[0]
        n_failed = conn.execute("SELECT COUNT(*) FROM failed_tickers").fetchone()[0]

    log.info("Done. %d rows written (%d provisional this run).", total, prov_total)
    log.info("%d rows still provisional - they refetch automatically next run.", still_prov)
    if n_failed:
        log.info("%d symbols in failed_tickers; retried automatically after %d days "
                 "(or run --retry-failed).", n_failed, RETRY_FAILED_AFTER_DAYS)


if __name__ == "__main__":
    main()