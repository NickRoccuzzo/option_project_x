# File: option_project_x/query_options.py
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import sqlite3
import time
import numpy as np
import pandas as pd
from datetime import datetime
from pathlib import Path

########################################################################################################################
# // INITIAL SETUP AND HELPER FUNCTIONS

# // Option Chain Data Source -- yfinance:
import yfinance as yf

# // 'Source of Truth' for tickers -- sectors/industries/tickers:
TICKERS_FILE = 'tickers.json'

# // SQLiteDB File (/local) -- option chain data is stored here:
DB_BASENAME = f"options_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
SQLITE_DB_FILE = os.path.abspath(DB_BASENAME)
DB_URL = f"sqlite:///{SQLITE_DB_FILE}"

# Make sure helper modules use the same DB file
os.environ["DB_URL"] = DB_URL

# // Logging config
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    handlers=[
        RotatingFileHandler(
            "option_ingest.log",
            maxBytes=5 * 1024 * 1024,  # rotate
            backupCount=0  # no backups, log gets deleted at 5MB
        ),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger(__name__)


def cleanup_old_db_archives(current_db_file):
    current_path = Path(current_db_file).resolve()
    db_files = sorted(
        Path(current_path.parent).glob("options_*.db"),
        key=lambda p: p.stat().st_mtime,
        reverse=True
    )

    # Skip index 0 (current run) and index 1 (the one prior snapshot we want to keep)
    for db_file in db_files[2:]:
        try:
            db_file.unlink()
            logger.info(f"Deleted old archive: {db_file.name}")
        except Exception as e:
            logger.warning(f"Could not delete {db_file.name}: {e}")


# // Divide-against-zero-helper
def safe_divide(n: float, d: float) -> float:
    if n is None or d is None or d == 0 or np.isnan(n) or np.isnan(d):
        return 0.0
    return n / d


def interpret_unusualness(r: float) -> str:
    if r is None or not np.isfinite(r) or r <= 4.0:
        return "unranked"
    if r <= 5.0:  return "4-5x"
    if r <= 7.0:  return "5-7x"
    if r <= 10.0: return "7-10x"
    if r <= 20.0: return "10-20x"
    if r <= 40.0: return "20-40x"
    if r <= 60.0: return "40-60x"
    return "60x"

UNUSUAL_THRESHOLDS = {"4-5x", "5-7x", "7-10x", "10-20x", "20-40x", "40-60x", "60x"}

# // used for 'market structure report' downstream, which is then used in the dash page 'market_structure.py'
OTM_THRESHOLD = 0.30  # -- ±30% OTM


########################################################################################################################

# ── DIFF PATCH: load previous snapshot into in-memory dicts ────────────────
#
# We need three lookups keyed on the data we have at diff-write time:
#
#   _prev_option_chain[(ticker, expiration_date)]  → row dict
#   _prev_market_structure[ticker]                 → row dict (top expiry only)
#   _prev_unusual[(ticker, expiration_date, side)] → total_spent int
#
# Loading happens once at startup from the previous DB file (if any),
# so the cost is a few hundred milliseconds total — not per-ticker.

import re as _re

_DIFF_TS_RE   = _re.compile(r"options_(\d{8}_\d{6})\.db")
_prev_db_path = None            # Path object or None
_prev_option_chain     = {}
_prev_market_structure = {}
_prev_unusual          = {}

_prev_candidates = sorted(
    [
        p for p in Path(".").glob("options_*.db")
        if _DIFF_TS_RE.match(p.name)
        and str(p.resolve()) != SQLITE_DB_FILE          # exclude the current (empty) DB
    ],
    key=lambda p: _DIFF_TS_RE.match(p.name).group(1),  # sort by timestamp string
)

if _prev_candidates:
    _prev_db_path = _prev_candidates[-1]                # most recent prior snapshot
    logger.info(f"[DIFF] Previous snapshot: {_prev_db_path.name}")
    try:
        with sqlite3.connect(str(_prev_db_path)) as _pc:
            # option_chain — only the columns we need for deltas
            _oc_df = pd.read_sql_query(
                """
                SELECT ticker, expiration_date, spot_price,
                       call_OI_sum, put_OI_sum,
                       call_vol_sum, put_vol_sum,
                       call_premium_OI + call_premium_OI_2nd + call_premium_OI_3rd AS call_prem,
                       put_premium_OI  + put_premium_OI_2nd  + put_premium_OI_3rd  AS put_prem,
                       otm_call_premium_total, otm_put_premium_total
                FROM option_chain
                """,
                _pc,
            )
            for _, _r in _oc_df.iterrows():
                _prev_option_chain[(_r["ticker"], _r["expiration_date"])] = _r.to_dict()

            # market_structure — only score + structure direction
            _ms_df = pd.read_sql_query(
                "SELECT ticker, expiration_date, final_score, structure FROM market_structure_report",
                _pc,
            )
            for _, _r in _ms_df.iterrows():
                _prev_market_structure[_r["ticker"]] = _r.to_dict()

            # unusual_volume_report — total_spent per (ticker, expiry, side)
            _uv_df = pd.read_sql_query(
                "SELECT ticker, expiration_date, side, total_spent FROM unusual_volume_report",
                _pc,
            )
            for _, _r in _uv_df.iterrows():
                _prev_unusual[(_r["ticker"], _r["expiration_date"], _r["side"])] = int(
                    _r["total_spent"] or 0
                )

        logger.info(
            f"[DIFF] Loaded {len(_prev_option_chain)} OC rows, "
            f"{len(_prev_market_structure)} MS rows, "
            f"{len(_prev_unusual)} UV rows from prev snapshot"
        )
    except Exception as _load_err:
        logger.warning(f"[DIFF] Could not load prev snapshot data: {_load_err}")
        _prev_db_path = None   # disable diff for this run
else:
    logger.info("[DIFF] No previous snapshot found — diff will be skipped this run")
# ── END DIFF PATCH ──────────────────────────────────────────────────────────


########################################################################################################################

# // MAIN INGEST
def pull_option_chain(ticker, expiration_date):
    # building blocks for the call and put option chains
    try:
        option_chain = ticker.option_chain(expiration_date)
    except Exception as e:
        logger.warning(f"No option chain for {ticker.ticker} @ {expiration_date}: {e}")
        return None
        # defensive check
    if option_chain is None or option_chain.calls is None or option_chain.puts is None:
        logger.warning(f"Empty option chain for {ticker.ticker} @ {expiration_date}")
        return None

    calls, puts = option_chain.calls.copy(), option_chain.puts.copy()

    # quick sanitization
    calls[['volume', 'openInterest', 'impliedVolatility']] = calls[
        ['volume', 'openInterest', 'impliedVolatility']].fillna(0)
    puts[['volume', 'openInterest', 'impliedVolatility']] = puts[
        ['volume', 'openInterest', 'impliedVolatility']].fillna(0)

    # // OI-Based Logic -->
    call_OI = calls[calls.openInterest > 0]
    put_OI = puts[puts.openInterest > 0]

    # initialize so they always exist
    calls_sorted_by_OI = pd.DataFrame()
    put_options_sorted_by_OI = pd.DataFrame()

    # calls - get top 3 (NOW WITH IV)
    if not call_OI.empty:
        calls_sorted_by_OI = call_OI.sort_values('openInterest', ascending=False)

        # Calculate premium for largest OI call: OI * lastPrice * 100
        call_1st_last_price = float(calls_sorted_by_OI.iloc[0].lastPrice)
        call_1st_premium = int(calls_sorted_by_OI.iloc[0].openInterest * call_1st_last_price * 100)

        call_contract_with_largest_OI = (
            calls_sorted_by_OI.iloc[0].strike,
            calls_sorted_by_OI.iloc[0].volume,
            calls_sorted_by_OI.iloc[0].openInterest,
            calls_sorted_by_OI.iloc[0].impliedVolatility,
            call_1st_premium
        )

        # Calculate premium for 2nd largest OI call
        if len(calls_sorted_by_OI) > 1:
            call_2nd_last_price = float(calls_sorted_by_OI.iloc[1].lastPrice)
            call_2nd_premium = int(calls_sorted_by_OI.iloc[1].openInterest * call_2nd_last_price * 100)
            call_contract_with_2nd_largest_OI = (
                calls_sorted_by_OI.iloc[1].strike,
                calls_sorted_by_OI.iloc[1].volume,
                calls_sorted_by_OI.iloc[1].openInterest,
                calls_sorted_by_OI.iloc[1].impliedVolatility,
                call_2nd_premium
            )
        else:
            call_contract_with_2nd_largest_OI = (None, 0.0, 0, 0.0, 0)

        # Calculate premium for 3rd largest OI call
        if len(calls_sorted_by_OI) > 2:
            call_3rd_last_price = float(calls_sorted_by_OI.iloc[2].lastPrice)
            call_3rd_premium = int(calls_sorted_by_OI.iloc[2].openInterest * call_3rd_last_price * 100)
            call_contract_with_3rd_largest_OI = (
                calls_sorted_by_OI.iloc[2].strike,
                calls_sorted_by_OI.iloc[2].volume,
                calls_sorted_by_OI.iloc[2].openInterest,
                calls_sorted_by_OI.iloc[2].impliedVolatility,
                call_3rd_premium
            )
        else:
            call_contract_with_3rd_largest_OI = (None, 0.0, 0, 0.0, 0)
    else:
        call_contract_with_largest_OI = (None, 0.0, 0, 0.0, 0)
        call_contract_with_2nd_largest_OI = (None, 0.0, 0, 0.0, 0)
        call_contract_with_3rd_largest_OI = (None, 0.0, 0, 0.0, 0)

    # puts - get top 3 (NOW WITH IV)
    if not put_OI.empty:
        put_options_sorted_by_OI = put_OI.sort_values('openInterest', ascending=False)

        # Calculate premium for largest OI put: OI * lastPrice * 100
        put_1st_last_price = float(put_options_sorted_by_OI.iloc[0].lastPrice)
        put_1st_premium = int(put_options_sorted_by_OI.iloc[0].openInterest * put_1st_last_price * 100)

        put_contract_with_largest_OI = (
            put_options_sorted_by_OI.iloc[0].strike,
            put_options_sorted_by_OI.iloc[0].volume,
            put_options_sorted_by_OI.iloc[0].openInterest,
            put_options_sorted_by_OI.iloc[0].impliedVolatility,
            put_1st_premium
        )

        # Calculate premium for 2nd largest OI put
        if len(put_options_sorted_by_OI) > 1:
            put_2nd_last_price = float(put_options_sorted_by_OI.iloc[1].lastPrice)
            put_2nd_premium = int(put_options_sorted_by_OI.iloc[1].openInterest * put_2nd_last_price * 100)
            put_contract_with_2nd_largest_OI = (
                put_options_sorted_by_OI.iloc[1].strike,
                put_options_sorted_by_OI.iloc[1].volume,
                put_options_sorted_by_OI.iloc[1].openInterest,
                put_options_sorted_by_OI.iloc[1].impliedVolatility,
                put_2nd_premium
            )
        else:
            put_contract_with_2nd_largest_OI = (None, 0.0, 0, 0.0, 0)

        # Calculate premium for 3rd largest OI put
        if len(put_options_sorted_by_OI) > 2:
            put_3rd_last_price = float(put_options_sorted_by_OI.iloc[2].lastPrice)
            put_3rd_premium = int(put_options_sorted_by_OI.iloc[2].openInterest * put_3rd_last_price * 100)
            put_contract_with_3rd_largest_OI = (
                put_options_sorted_by_OI.iloc[2].strike,
                put_options_sorted_by_OI.iloc[2].volume,
                put_options_sorted_by_OI.iloc[2].openInterest,
                put_options_sorted_by_OI.iloc[2].impliedVolatility,
                put_3rd_premium
            )
        else:
            put_contract_with_3rd_largest_OI = (None, 0.0, 0, 0.0, 0)
    else:
        put_contract_with_largest_OI = (None, 0.0, 0, 0.0, 0)
        put_contract_with_2nd_largest_OI = (None, 0.0, 0, 0.0, 0)
        put_contract_with_3rd_largest_OI = (None, 0.0, 0, 0.0, 0)

    # SUM of option chains 'openInterest'
    call_options_OI_sum = calls.openInterest.sum()
    put_options_OI_sum = puts.openInterest.sum()

    # // Volume-based logic (NOW WITH IV)
    valid_call_vol = calls[calls.volume > 0]
    valid_put_vol = puts[puts.volume > 0]

    # calls
    if not valid_call_vol.empty:
        calls_sorted_by_volume = valid_call_vol.sort_values('volume', ascending=False).iloc[0]
        call_last_price = float(calls_sorted_by_volume.lastPrice)
        call_total_spent = int(call_last_price * 100 * calls_sorted_by_volume.volume)

        call_contract_with_largest_volume = (
            calls_sorted_by_volume.strike,
            calls_sorted_by_volume.volume,
            calls_sorted_by_volume.openInterest,
            calls_sorted_by_volume.impliedVolatility,
            call_total_spent,
        )
    else:
        call_contract_with_largest_volume = (None, 0.0, 0, 0.0, 0)
        call_last_price = 0.0
        call_total_spent = 0

    # puts
    if not valid_put_vol.empty:
        puts_sorted_by_volume = valid_put_vol.sort_values('volume', ascending=False).iloc[0]
        put_last_price = float(puts_sorted_by_volume.lastPrice)
        put_total_spent = int(put_last_price * 100 * puts_sorted_by_volume.volume)

        put_contract_with_largest_volume = (
            puts_sorted_by_volume.strike,
            puts_sorted_by_volume.volume,
            puts_sorted_by_volume.openInterest,
            puts_sorted_by_volume.impliedVolatility,
            put_total_spent,
        )
    else:
        put_contract_with_largest_volume = (None, 0.0, 0, 0.0, 0)
        put_last_price = 0.0
        put_total_spent = 0

    # SUM of option chains 'volume'
    call_options_volume_sum = int(calls["volume"].sum())
    put_options_volume_sum = int(puts["volume"].sum())

    # 'Unusual Volume' section
    top_call_volume_to_oi = safe_divide(call_contract_with_largest_volume[1], call_contract_with_largest_volume[2])
    top_put_volume_to_oi = safe_divide(put_contract_with_largest_volume[1], put_contract_with_largest_volume[2])

    top_call_volume_to_chainOI = safe_divide(call_contract_with_largest_volume[1], call_options_OI_sum)
    top_put_volume_to_chainOI = safe_divide(put_contract_with_largest_volume[1], put_options_OI_sum)

    unusual_call = (top_call_volume_to_oi * 0.75) + (top_call_volume_to_chainOI * 0.25)
    unusual_put = (top_put_volume_to_oi * 0.75) + (top_put_volume_to_chainOI * 0.25)

    def to_py_tuple(tup):
        """
        Convert into native Python types.
        Accepts either:
          (strike, volume, oi, iv) or
          (strike, volume, oi, iv, premium)
        """
        if tup is None:
            return (0.0, 0, 0, 0.0, 0)

        if len(tup) == 4:
            strike, vol, oi, iv = tup
            premium = 0
        elif len(tup) == 5:
            strike, vol, oi, iv, premium = tup
        else:
            raise ValueError(f"Unexpected tuple length {len(tup)} for {tup!r}")

        if strike is None:
            return (0.0, 0, 0, 0.0, 0)

        return (
            float(strike),
            int(vol or 0),
            int(oi or 0),
            float(iv or 0),
            int(premium or 0),
        )

    def get_contract_symbol(df, idx):
        if df is None or df.empty or len(df) <= idx:
            return None
        val = df.iloc[idx].get("contractSymbol")
        return str(val) if pd.notna(val) else None

    # // FINAL DICTIONARY (NOW WITH IV):
    result = {
        "ticker": ticker.ticker,
        "expiration_date": expiration_date,

        # Open Interest
        "call_contract_with_largest_OI": to_py_tuple(call_contract_with_largest_OI),
        "call_contract_with_2nd_largest_OI": to_py_tuple(call_contract_with_2nd_largest_OI),
        "call_contract_with_3rd_largest_OI": to_py_tuple(call_contract_with_3rd_largest_OI),
        "put_contract_with_largest_OI": to_py_tuple(put_contract_with_largest_OI),
        "put_contract_with_2nd_largest_OI": to_py_tuple(put_contract_with_2nd_largest_OI),
        "put_contract_with_3rd_largest_OI": to_py_tuple(put_contract_with_3rd_largest_OI),
        "call_options_OI_sum": int(call_options_OI_sum),
        "put_options_OI_sum": int(put_options_OI_sum),

        # Volume
        "call_with_the_largest_volume": to_py_tuple(call_contract_with_largest_volume),
        "put_with_the_largest_volume": to_py_tuple(put_contract_with_largest_volume),
        "call_options_volume_sum": call_options_volume_sum,
        "put_options_volume_sum": put_options_volume_sum,

        # Unusual Report
        "call_unusualness": interpret_unusualness(unusual_call),
        "put_unusualness": interpret_unusualness(unusual_put),
        "call_last_price": call_last_price,
        "call_total_spent": call_total_spent,
        "put_last_price": put_last_price,
        "put_total_spent": put_total_spent,

        # Store raw dataframes for GEX processing
        "_calls_df": calls,
        "_puts_df": puts,

        # Contract Symbols
        "call_contractSymbol_OI": get_contract_symbol(calls_sorted_by_OI, 0),
        "call_contractSymbol_OI_2nd": get_contract_symbol(calls_sorted_by_OI, 1),
        "call_contractSymbol_OI_3rd": get_contract_symbol(calls_sorted_by_OI, 2),

        "put_contractSymbol_OI": get_contract_symbol(put_options_sorted_by_OI, 0),
        "put_contractSymbol_OI_2nd": get_contract_symbol(put_options_sorted_by_OI, 1),
        "put_contractSymbol_OI_3rd": get_contract_symbol(put_options_sorted_by_OI, 2),
    }

    return result


# ── load & flatten tickers.json ──
with open(TICKERS_FILE) as f:
    raw = json.load(f)

all_tickers = [
    {
        "symbol": t["symbol"],
        "full_name": t["full_name"],
        "sector": sector,
        "industry": industry
    }
    for sector, inds in raw.items()
    for industry, ts in inds.items()
    for t in ts
]


# expose for orchestrator
options_dictionary = []
unusual_volume_report = []

for info in all_tickers:
    sym = info["symbol"]
    logger.info(f"Starting {sym}")
    ticker = yf.Ticker(sym)

    # Get spot price once (used for all expirations)
    try:
        spot_price = ticker.fast_info['last_price']
    except Exception as e:
        logger.error(f"Could not fetch spot price for {sym}: {e}")
        time.sleep(1.1)
        continue

    try:
        expirations = ticker.options
    except Exception as e:
        logger.error(f"Failed fetching expirations for {sym}: {e}", exc_info=True)
        time.sleep(1.1)
        continue

    rows_this_ticker = []
    unusual_this_ticker = []

    # 1) pull every expiration
    for exp in expirations:
        row = pull_option_chain(ticker, exp)
        if not row:
            continue

        # inject metadata
        row.update({
            "ticker": sym,
            "sector": info["sector"],
            "industry": info["industry"],
            "spot_price": float(spot_price),
        })

        # OTM premium totals — computed here where spot_price is known
        # Premium = OI * lastPrice * 100  (dollar value of open interest)
        _calls_df = row.get("_calls_df")
        _puts_df  = row.get("_puts_df")
        if _calls_df is not None and _puts_df is not None:
            _sp = float(spot_price)
            _c = _calls_df.copy()
            _p = _puts_df.copy()
            _c["_prem"] = _c["openInterest"] * _c["lastPrice"].fillna(0) * 100
            _p["_prem"] = _p["openInterest"] * _p["lastPrice"].fillna(0) * 100
            row["otm_call_premium_total"] = int(_c.loc[_c["strike"] > _sp, "_prem"].sum())
            row["otm_put_premium_total"]  = int(_p.loc[_p["strike"] < _sp, "_prem"].sum())
        else:
            row["otm_call_premium_total"] = 0
            row["otm_put_premium_total"]  = 0
        rows_this_ticker.append(row)

        # 2) build unusual‑volume rows
        if row["call_unusualness"] in UNUSUAL_THRESHOLDS:
            unusual_this_ticker.append({
                "ticker": sym,
                **{k: row[k] for k in ("sector", "industry")},
                "expiration_date": exp,
                "side": "call",
                **dict(zip(
                    ["strike", "volume", "openInterest"],
                    row["call_with_the_largest_volume"][:3]  # Only first 3 (strike, vol, oi)
                )),
                "unusualness": row["call_unusualness"],
                "total_spent": row["call_total_spent"],
            })
        if row["put_unusualness"] in UNUSUAL_THRESHOLDS:
            unusual_this_ticker.append({
                "ticker": sym,
                **{k: row[k] for k in ("sector", "industry")},
                "expiration_date": exp,
                "side": "put",
                **dict(zip(
                    ["strike", "volume", "openInterest"],
                    row["put_with_the_largest_volume"][:3]  # Only first 3
                )),
                "unusualness": row["put_unusualness"],
                "total_spent": row["put_total_spent"],
            })



    # 4) keep for in‑memory lists
    options_dictionary.extend(rows_this_ticker)
    unusual_volume_report.extend(unusual_this_ticker)


    # 5) write as you go (survives crashes mid‑run)
    if rows_this_ticker:
        from upsert_options import upsert_rows

        upsert_rows(rows_this_ticker)
    if unusual_this_ticker:
        from upsert_options import upsert_unusual_report

        upsert_unusual_report(unusual_this_ticker)


    # ─── compute & upsert Market Structure for this ticker ───
    from upsert_options import upsert_market_structure

    conn = sqlite3.connect(SQLITE_DB_FILE)
    df_ms = pd.read_sql_query(
        """
        SELECT
          expiration_date,
          call_strike_OI   AS max_call_strike,
          put_strike_OI    AS max_put_strike,
          call_OI_OI       AS max_call_oi,
          put_OI_OI        AS max_put_oi,
          sector, industry
        FROM option_chain
        WHERE ticker = :sym
        """,
        conn,
        params={"sym": sym},
        parse_dates=["expiration_date"]
    )
    conn.close()

    if not df_ms.empty:
        # strip tz, normalize to midnight
        df_ms["expiration_date"] = (
            df_ms["expiration_date"]
            .dt.tz_localize(None)
            .dt.normalize()
        )
        today = pd.Timestamp.utcnow().normalize().date()

        # days‑to‑expiry
        df_ms["days_to_expiry"] = df_ms["expiration_date"].dt.date.map(
            lambda exp: (exp - today).days
        )
        df_ms = df_ms[df_ms["days_to_expiry"] >= 0]

        # mid‑strike vs spot & pct_diff
        df_ms["mid_strike"] = (df_ms["max_call_strike"] + df_ms["max_put_strike"]) / 2
        try:
            df_ms = df_ms.dropna(subset=["mid_strike"])
            df_ms["pct_diff"] = df_ms["mid_strike"] / spot_price - 1
            # filter ±30% only if it exists in the first place:
            df_ms = df_ms[df_ms["pct_diff"].abs() >= OTM_THRESHOLD]
        except Exception:
            # couldn't get price → nothing to process for this ticker
            df_ms = df_ms.iloc[0:0]

    # ── DIFF PATCH: build dte_lookup before ms_row is extracted ────────────
    # Maps expiration_date string → days_to_expiry for use in diff rows.
    _dte_lookup = {}
    if not df_ms.empty:
        for _, _dr in df_ms.iterrows():
            _dte_lookup[_dr["expiration_date"].strftime("%Y-%m-%d")] = int(
                _dr["days_to_expiry"]
            )
    # ── END DIFF PATCH ──────────────────────────────────────────────────────

    ms_row = {}    # ensure ms_row is always defined for the diff block below

    if not df_ms.empty:
        # bullish/bearish
        df_ms["structure"] = df_ms["pct_diff"].apply(
            lambda x: "BULLISH" if x > 0 else "BEARISH"
        )
        # avg OI
        df_ms["avg_oi"] = (
                                  df_ms["max_call_oi"] + df_ms["max_put_oi"]
                          ) / 2
        # pairedness
        df_ms["pairedness"] = df_ms.apply(
            lambda r: (
                    min(r["max_call_strike"], r["max_put_strike"])
                    / max(r["max_call_strike"], r["max_put_strike"])
            ) if (r["max_call_strike"] and r["max_put_strike"]) else 0,
            axis=1
        )
        # final score
        df_ms["final_score"] = (
                                       df_ms["pct_diff"].abs() * df_ms["avg_oi"]
                                       * (1 + df_ms["days_to_expiry"] / 365)
                               ) * (1 + df_ms["pairedness"])

        # pick top row
        idx = df_ms["final_score"].idxmax()
        top = df_ms.loc[[idx]].copy()
        top["pct_diff"] = (top["pct_diff"] * 100).round(1)
        top["avg_oi"] = top["avg_oi"].round(0).astype(int)
        top["pairedness"] = top["pairedness"].round(2)
        top["final_score"] = top["final_score"].round(2)
        top["expiration_date"] = top["expiration_date"].dt.strftime("%Y-%m-%d")

        ms_row = top[[
            "expiration_date", "sector", "industry", "structure",
            "pct_diff", "avg_oi", "days_to_expiry",
            "pairedness", "final_score"
        ]].iloc[0].to_dict()
        ms_row["ticker"] = sym

        upsert_market_structure([ms_row])


    # ── DIFF PATCH: compute and write per-expiry diff rows ─────────────────
    #
    # Runs immediately after upsert_market_structure so both tables are
    # fully written before we move to the next ticker.
    #
    # Logic:
    #   • Iterate every option-chain row for this ticker.
    #   • Look up the matching row from the previous snapshot.
    #   • Skip expiries that didn't exist in the previous snapshot
    #     (no meaningful delta to report).
    #   • Populate market-structure diff fields only for the top expiry
    #     (ms_row["expiration_date"]); leave them NULL for all others.
    #   • Batch-upsert all diff rows in one call.

    if _prev_db_path is not None and rows_this_ticker:
        from upsert_options import upsert_snapshot_diff

        # Index current unusual flow for this ticker by (expiry, side)
        _curr_uv_idx = {
            (r["expiration_date"], r["side"]): int(r["total_spent"] or 0)
            for r in unusual_this_ticker
        }

        _top_expiry    = ms_row.get("expiration_date")       # may be "" if df_ms was empty
        _prev_ms_row   = _prev_market_structure.get(sym, {})
        _now_iso       = datetime.now().isoformat(timespec="seconds")
        _prev_db_name  = _prev_db_path.name
        _curr_db_name  = os.path.basename(SQLITE_DB_FILE)

        _diff_rows = []
        for _oc_row in rows_this_ticker:
            _exp = _oc_row["expiration_date"]
            _prev_oc = _prev_option_chain.get((sym, _exp))
            if _prev_oc is None:
                continue   # new expiry — no meaningful delta yet

            # ── spot ──────────────────────────────────────────────────────
            _sp_prev    = float(_prev_oc.get("spot_price") or 0)
            _sp_curr    = float(_oc_row.get("spot_price") or 0)
            _spot_chg   = round(((_sp_curr / _sp_prev) - 1.0) * 100, 4) if _sp_prev else 0.0

            # ── OI totals ──────────────────────────────────────────────────
            _coi_p = int(_prev_oc.get("call_OI_sum") or 0)
            _coi_c = int(_oc_row["call_options_OI_sum"])
            _poi_p = int(_prev_oc.get("put_OI_sum") or 0)
            _poi_c = int(_oc_row["put_options_OI_sum"])

            # ── volume totals (intraday flow) ──────────────────────────────
            _cvol_p = int(_prev_oc.get("call_vol_sum") or 0)
            _cvol_c = int(_oc_row["call_options_volume_sum"])
            _pvol_p = int(_prev_oc.get("put_vol_sum") or 0)
            _pvol_c = int(_oc_row["put_options_volume_sum"])

            # ── top-3 OI premium totals ────────────────────────────────────
            _cprem_p = int(_prev_oc.get("call_prem") or 0)
            _cprem_c = sum(
                _oc_row[k][4]
                for k in (
                    "call_contract_with_largest_OI",
                    "call_contract_with_2nd_largest_OI",
                    "call_contract_with_3rd_largest_OI",
                )
            )
            _pprem_p = int(_prev_oc.get("put_prem") or 0)
            _pprem_c = sum(
                _oc_row[k][4]
                for k in (
                    "put_contract_with_largest_OI",
                    "put_contract_with_2nd_largest_OI",
                    "put_contract_with_3rd_largest_OI",
                )
            )

            # ── OTM premium totals ─────────────────────────────────────────
            _otm_cp = int(_prev_oc.get("otm_call_premium_total") or 0)
            _otm_cc = int(_oc_row.get("otm_call_premium_total") or 0)
            _otm_pp = int(_prev_oc.get("otm_put_premium_total") or 0)
            _otm_pc = int(_oc_row.get("otm_put_premium_total") or 0)

            # ── unusual flow for this specific expiry ─────────────────────
            _uv_call_p = _prev_unusual.get((sym, _exp, "call"), 0)
            _uv_call_c = _curr_uv_idx.get((_exp, "call"), 0)
            _uv_put_p  = _prev_unusual.get((sym, _exp, "put"), 0)
            _uv_put_c  = _curr_uv_idx.get((_exp, "put"), 0)

            # ── market structure (top expiry only) ────────────────────────
            _is_top = (_exp == _top_expiry)
            if _is_top and ms_row:
                _sc_prev    = float(_prev_ms_row.get("final_score") or 0)
                _sc_curr    = float(ms_row.get("final_score") or 0)
                _sc_delta   = round(_sc_curr - _sc_prev, 2)
                _str_prev   = _prev_ms_row.get("structure")
                _str_curr   = ms_row.get("structure")
                _flipped    = 1 if (_str_prev and _str_curr and _str_prev != _str_curr) else 0
                # conviction: score improved despite spot moving against structure
                _conviction = round(_sc_delta / (abs(_spot_chg) + 0.001), 3)
            else:
                _sc_prev = _sc_curr = _sc_delta = None
                _str_prev = _str_curr = None
                _flipped = None
                _conviction = None

            _diff_rows.append({
                "ticker":           sym,
                "expiration_date":  _exp,
                "sector":           _oc_row["sector"],
                "industry":         _oc_row["industry"],
                "days_to_expiry":   _dte_lookup.get(_exp),
                "snapshot_prev":    _prev_db_name,
                "snapshot_curr":    _curr_db_name,
                "computed_at":      _now_iso,

                "spot_prev":        _sp_prev,
                "spot_curr":        _sp_curr,
                "spot_chg_pct":     _spot_chg,

                "call_oi_prev":     _coi_p,
                "call_oi_curr":     _coi_c,
                "call_oi_delta":    _coi_c - _coi_p,
                "put_oi_prev":      _poi_p,
                "put_oi_curr":      _poi_c,
                "put_oi_delta":     _poi_c - _poi_p,

                "call_vol_delta":   _cvol_c - _cvol_p,
                "put_vol_delta":    _pvol_c - _pvol_p,

                "call_prem_prev":   _cprem_p,
                "call_prem_curr":   _cprem_c,
                "call_prem_delta":  _cprem_c - _cprem_p,
                "put_prem_prev":    _pprem_p,
                "put_prem_curr":    _pprem_c,
                "put_prem_delta":   _pprem_c - _pprem_p,

                "otm_call_delta":   _otm_cc - _otm_cp,
                "otm_put_delta":    _otm_pc - _otm_pp,

                "unusual_call_prev":  _uv_call_p,
                "unusual_call_curr":  _uv_call_c,
                "unusual_call_delta": _uv_call_c - _uv_call_p,
                "unusual_put_prev":   _uv_put_p,
                "unusual_put_curr":   _uv_put_c,
                "unusual_put_delta":  _uv_put_c - _uv_put_p,

                "score_prev":        _sc_prev,
                "score_curr":        _sc_curr,
                "score_delta":       _sc_delta,
                "structure_prev":    _str_prev,
                "structure_curr":    _str_curr,
                "structure_flipped": _flipped,
                "conviction_score":  _conviction,
            })

        if _diff_rows:
            upsert_snapshot_diff(_diff_rows)
            logger.debug(f"[DIFF] Wrote {len(_diff_rows)} diff rows for {sym}")
    # ── END DIFF PATCH ──────────────────────────────────────────────────────


    logger.info(
        f"Finished {sym}: {len(rows_this_ticker)} rows / {len(unusual_this_ticker)} unusual")
    time.sleep(0.72)

# only after the full run completes successfully
cleanup_old_db_archives(SQLITE_DB_FILE)
logger.info(f"Archive cleanup complete. Keeping: {os.path.basename(SQLITE_DB_FILE)}")