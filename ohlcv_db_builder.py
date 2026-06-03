"""
ohlcv_db_builder.py
-------------------
Reads all ticker symbols from tickers.json, then:
  - First run  : fetches full price history for every symbol → OHLCV.db
  - Subsequent : fetches only the missing days since last stored date (incremental)

Also maintains a `failed_tickers` table so permanently delisted / bad symbols
are skipped on future runs instead of being retried endlessly.

Requirements:
    pip install yfinance pandas
"""

import json
import logging
import sqlite3
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import yfinance as yf

# ── Config ────────────────────────────────────────────────────────────────────
TICKERS_FILE = Path("tickers.json")
DB_FILE = Path("OHLCV.db")
BATCH_SIZE = 50       # symbols per yf.download() call
REQUEST_DELAY = 1.0      # seconds to pause between batches (be polite to the API)
HISTORY_START = "1990-01-01"   # used instead of period="max" (universally supported)
LOG_LEVEL = logging.INFO

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


# ── DB helpers ────────────────────────────────────────────────────────────────
def init_db(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS ohlcv (
            symbol  TEXT    NOT NULL,
            date    TEXT    NOT NULL,   -- ISO-8601 (YYYY-MM-DD)
            open    REAL,
            high    REAL,
            low     REAL,
            close   REAL,
            volume  INTEGER,
            PRIMARY KEY (symbol, date)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_symbol ON ohlcv (symbol)")

    # Tracks symbols that permanently fail so we don't retry them every run.
    # You can manually DELETE from this table if a ticker re-lists.
    conn.execute("""
        CREATE TABLE IF NOT EXISTS failed_tickers (
            symbol     TEXT PRIMARY KEY,
            reason     TEXT,
            first_seen TEXT
        )
    """)
    conn.commit()


def get_last_dates(conn: sqlite3.Connection) -> dict[str, str]:
    """Return {symbol: last_stored_date} for every symbol that has any rows."""
    rows = conn.execute(
        "SELECT symbol, MAX(date) FROM ohlcv GROUP BY symbol"
    ).fetchall()
    return {row[0]: row[1] for row in rows}


def get_failed_symbols(conn: sqlite3.Connection) -> set[str]:
    """Return the set of symbols recorded as permanently failed."""
    rows = conn.execute("SELECT symbol FROM failed_tickers").fetchall()
    return {row[0] for row in rows}


def mark_failed(conn: sqlite3.Connection, symbol: str, reason: str) -> None:
    """Record a symbol as permanently failed (INSERT OR IGNORE keeps first_seen intact)."""
    conn.execute(
        "INSERT OR IGNORE INTO failed_tickers (symbol, reason, first_seen) VALUES (?,?,?)",
        (symbol, reason, str(date.today())),
    )
    conn.commit()


def _safe_float(v) -> float | None:
    """Return float(v), or None if v is NaN / un-convertible."""
    try:
        f = float(v)
        return None if f != f else f   # f != f is True only for NaN
    except (TypeError, ValueError):
        return None


def _safe_int(v) -> int | None:
    try:
        f = float(v)
        return None if f != f else int(f)
    except (TypeError, ValueError):
        return None


def upsert_df(conn: sqlite3.Connection, symbol: str, df: pd.DataFrame) -> int:
    """Insert-or-replace rows from a yfinance history DataFrame. Returns row count."""
    if df is None or df.empty:
        return 0

    # ── Normalise columns ────────────────────────────────────────────────────
    # Newer yfinance versions can return MultiIndex columns (Price, Ticker) even
    # after an xs() call, or use lowercase names.  Flatten and Title-case so we
    # can always do df["Open"], df["Close"], etc. safely.
    if isinstance(df.columns, pd.MultiIndex):
        df = df.copy()
        df.columns = df.columns.get_level_values(0)

    df.columns = [str(c).strip().capitalize() for c in df.columns]

    # Confirm the expected columns are present after normalisation
    required = {"Open", "High", "Low", "Close", "Volume"}
    missing  = required - set(df.columns)
    if missing:
        log.warning("%-10s  skipping – columns missing after normalise: %s", symbol, missing)
        return 0

    rows = [
        (
            symbol,
            str(ts.date()),
            _safe_float(row.get("Open")),
            _safe_float(row.get("High")),
            _safe_float(row.get("Low")),
            _safe_float(row.get("Close")),
            _safe_int(row.get("Volume")),
        )
        for ts, row in df.iterrows()
    ]

    conn.executemany(
        "INSERT OR REPLACE INTO ohlcv (symbol, date, open, high, low, close, volume) "
        "VALUES (?,?,?,?,?,?,?)",
        rows,
    )
    conn.commit()
    return len(rows)


# ── Ticker extraction ─────────────────────────────────────────────────────────
def load_symbols(path: Path) -> list[str]:
    """Walk the nested JSON and return a deduplicated, sorted list of symbols.

    Strips any leading '$' that some data sources prefix to ticker symbols —
    yfinance does not accept the '$AAPL' format, only 'AAPL'.
    """
    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    symbols: set[str] = set()

    def _walk(node):
        if isinstance(node, dict):
            for v in node.values():
                _walk(v)
        elif isinstance(node, list):
            for item in node:
                if isinstance(item, dict) and "symbol" in item:
                    sym = item["symbol"].strip().lstrip("$").upper()
                    if sym:
                        symbols.add(sym)
                else:
                    _walk(item)

    _walk(data)
    return sorted(symbols)


# ── Fetch helpers ─────────────────────────────────────────────────────────────
def fetch_batch(symbols: list[str], **kwargs) -> dict[str, pd.DataFrame]:
    """
    Download a batch of symbols via yf.download().
    Returns {symbol: DataFrame} with per-ticker OHLCV frames.
    Handles both single and multi-ticker output shapes transparently.
    """
    if not symbols:
        return {}

    dl = yf.download(
        tickers=symbols,
        progress=False,
        auto_adjust=True,   # adjusted prices; removes 'Adj Close' redundancy
        actions=False,
        **kwargs,
    )

    if dl.empty:
        return {}

    results: dict[str, pd.DataFrame] = {}

    if len(symbols) == 1:
        # Single ticker → flat columns (Open, High, Low, Close, Volume)
        results[symbols[0]] = dl
    else:
        # Multi-ticker → MultiIndex columns: (field, symbol) — or (Price, Ticker)
        # in newer yfinance.  Pivot so we get {symbol: DataFrame(OHLCV)}.
        for sym in symbols:
            try:
                # level=1 targets the ticker level regardless of what level 0 is named
                sym_df = dl.xs(sym, axis=1, level=1, drop_level=True)
                sym_df = sym_df.dropna(how="all")
                if not sym_df.empty:
                    results[sym] = sym_df
            except KeyError:
                # Symbol absent from response (delisted, bad ticker, etc.)
                pass

    return results


# ── Main ──────────────────────────────────────────────────────────────────────
def main() -> None:
    symbols = load_symbols(TICKERS_FILE)
    log.info("Loaded %d unique symbols from %s", len(symbols), TICKERS_FILE)

    with sqlite3.connect(DB_FILE) as conn:
        init_db(conn)

        # ── Filter out permanently-failed tickers ──────────────────────────
        failed_symbols = get_failed_symbols(conn)
        if failed_symbols:
            before = len(symbols)
            symbols = [s for s in symbols if s not in failed_symbols]
            log.info(
                "Skipping %d previously-failed symbols (see failed_tickers table); %d remain",
                before - len(symbols), len(symbols),
            )

        last_dates = get_last_dates(conn)

        # Split into two groups:
        #   new_symbols     → no data at all → fetch full history
        #   update_symbols  → have some data → fetch only missing tail
        new_symbols = [s for s in symbols if s not in last_dates]
        update_symbols = [s for s in symbols if s in last_dates]

        log.info(
            "%d new symbols (full history), %d existing symbols (incremental update)",
            len(new_symbols), len(update_symbols),
        )

        total_rows = 0

        # ── 1. Full-history fetch for new symbols ──────────────────────────
        num_batches = -(-len(new_symbols) // BATCH_SIZE)   # ceiling division
        batch_number = 0

        for i in range(0, len(new_symbols), BATCH_SIZE):
            batch = new_symbols[i : i + BATCH_SIZE]
            batch_number += 1
            log.info(
                "Full history  batch %d/%d  (symbols %d–%d of %d)",
                batch_number, num_batches,
                i + 1, i + len(batch), len(new_symbols),
            )

            data = fetch_batch(batch, start=HISTORY_START)

            responded = set(data.keys())
            no_data   = set(batch) - responded

            for sym in no_data:
                log.warning("%-10s  no data returned – marking as failed", sym)
                mark_failed(conn, sym, "no data on full-history fetch")

            for sym, df in data.items():
                n = upsert_df(conn, sym, df)
                total_rows += n
                log.debug("  %-10s  %d rows stored", sym, n)

            if data:
                time.sleep(REQUEST_DELAY)

        # ── 2. Incremental update for existing symbols ─────────────────────
        # Overlap by 1 day (fetch from last_date rather than last_date+1).
        # INSERT OR REPLACE silently handles the duplicate row.
        # This ensures a partial bar written during a mid-day run is corrected
        # the next time the script runs.
        by_start: dict[str, list[str]] = {}
        today = date.today()

        for sym in update_symbols:
            last = date.fromisoformat(last_dates[sym])
            if last >= today:
                log.debug("%-10s  already up to date (%s)", sym, last)
                continue
            # Go back 1 day to patch any previously-partial bar
            start = str(last - timedelta(days=1))
            by_start.setdefault(start, []).append(sym)

        for start_date, syms in sorted(by_start.items()):
            num_inc_batches = -(-len(syms) // BATCH_SIZE)
            inc_batch_number = 0

            for i in range(0, len(syms), BATCH_SIZE):
                batch = syms[i : i + BATCH_SIZE]
                inc_batch_number += 1
                log.info(
                    "Incremental   start=%s  batch %d/%d  (size %d)",
                    start_date, inc_batch_number, num_inc_batches, len(batch),
                )

                data = fetch_batch(batch, start=start_date)

                responded = set(data.keys())
                no_data = set(batch) - responded

                for sym in no_data:
                    log.warning("%-10s  no data returned – marking as failed", sym)
                    mark_failed(conn, sym, f"no data on incremental fetch from {start_date}")

                for sym, df in data.items():
                    n = upsert_df(conn, sym, df)
                    total_rows += n
                    log.debug("  %-10s  +%d rows", sym, n)

                if data:
                    time.sleep(REQUEST_DELAY)

    log.info("Done. %d total rows written to %s", total_rows, DB_FILE)
    log.info(
        "Tip: run  SELECT * FROM failed_tickers;  in OHLCV.db to review skipped symbols."
    )


if __name__ == "__main__":
    main()