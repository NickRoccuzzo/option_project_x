# File: option_project_x/query_options.py
import json
import logging
import re
from logging.handlers import RotatingFileHandler
import os
import sqlite3
import time
import numpy as np
import pandas as pd
from datetime import datetime, date as _date
from pathlib import Path

########################################################################################################################
# Data configurations and setup:
# ( Option Chain DATA ):
# ( current: yfinance module )
import yfinance as yf

# ( TICKER FILE ):
# (contains: {Sectors}{Industries}{Tickers}):
# Always next to this file, wherever the script is launched from.
TICKERS_FILE = Path(__file__).with_name('tickers.json')

# ( SQLITE DB FILE ) <-- option chain data stored here:
DB_BASENAME = f"options_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
SQLITE_DB_FILE = os.path.abspath(DB_BASENAME)
DB_URL = f"sqlite:///{SQLITE_DB_FILE}"

os.environ["DB_URL"] = DB_URL
# (Used for helper modules, so they use the same DB file)

# // LOGGING:
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    handlers=[
        RotatingFileHandler(
            "option_ingest.log",
            maxBytes=5 * 1024 * 1024,  # rotate at 5 MB
            backupCount=0              # no backups kept after rotation
        ),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger(__name__)

# // Divide-against-zero helper
def safe_divide(n: float, d: float) -> float:
    if n is None or d is None or d == 0 or np.isnan(n) or np.isnan(d):
        return 0.0
    return n / d


def interpret_unusualness(r: float) -> str:
    if r is None or not np.isfinite(r) or r <= 4.0:
        return "unranked"
    if r <= 5.0: return "4-5x"
    if r <= 7.0: return "5-7x"
    if r <= 10.0: return "7-10x"
    if r <= 20.0: return "10-20x"
    if r <= 40.0: return "20-40x"
    if r <= 60.0: return "40-60x"
    return "60x"


UNUSUAL_THRESHOLDS = {"4-5x", "5-7x", "7-10x", "10-20x", "20-40x", "40-60x", "60x"}

# ( Used for 'market structure report' downstream (option_project_x/pages/market_structure) )
OTM_THRESHOLD = 0.30  # ±30% OTM

# ( Regex for matching timestamped snapshot filenames — safe to define at module level )
DIFF_TS_RE = re.compile(r"options_(\d{8}_\d{6})\.db")


########################################################################################################################

def cleanup_old_db_archives(current_db_file):
    current_path = Path(current_db_file).resolve()
    db_files = sorted(
        Path(current_path.parent).glob("options_*.db"),
        key=lambda p: p.stat().st_mtime,
        reverse=True
    )
    # Keep index 0 (current run) and index 1 (prior snapshot for diff).
    # Delete everything older.
    for db_file in db_files[2:]:
        try:
            db_file.unlink()
            logger.info(f"Deleted old archive: {db_file.name}")
        except Exception as e:
            logger.warning(f"Could not delete {db_file.name}: {e}")


########################################################################################################################

_OI_EMPTY = (None, 0.0, 0, 0.0, 0)

# One option contract controls 100 shares. Every premium figure in this
# pipeline is (CONTRACT price x 100 x quantity). The underlying/ticker
# price is never a multiplier — spot is used only to classify OTM vs ITM
# in the otm_* totals below.
CONTRACT_MULTIPLIER = 100


def _safe_num(row, field: str, default=0.0) -> float:
    """Read a possibly-absent / NaN numeric field off a chain row."""
    try:
        val = getattr(row, field, None)
        if val is None or pd.isna(val):
            return default
        return float(val)
    except (TypeError, ValueError):
        return default


def _last_trade_iso(row):
    """
    ISO timestamp of a contract's last actual trade, or None.

    This is the field that separates real current-session flow from a row
    carried over from an earlier session. The pipeline previously dropped
    it, which is exactly why a stale row was indistinguishable from a
    fresh one after the fact.
    """
    try:
        val = getattr(row, "lastTradeDate", None)
        if val is None or pd.isna(val):
            return None
        return pd.Timestamp(val).isoformat()
    except (TypeError, ValueError):
        return None


def _chain_premium_totals(df: pd.DataFrame) -> dict:
    """
    Whole-chain premium totals for ONE side of ONE expiration.

    Two deliberately separate measures:

      flow_premium = volume x lastPrice x 100
          Dollars that changed hands. Priced at lastPrice because that is
          what actually transacted — no substitution, no mid, no spot.

      oi_premium   = openInterest x lastPrice x 100
          Notional value of every position still open. A stock, not a flow.

    Both sum across every strike, so they describe the full expiration
    rather than just its single largest contract.
    """
    empty = {"flow_premium": 0, "oi_premium": 0, "contracts": 0}
    if df is None or df.empty:
        return empty

    price = pd.to_numeric(df.get("lastPrice"), errors="coerce").fillna(0)
    vol   = pd.to_numeric(df.get("volume"), errors="coerce").fillna(0)
    oi    = pd.to_numeric(df.get("openInterest"), errors="coerce").fillna(0)

    return {
        "flow_premium": int((vol * price * CONTRACT_MULTIPLIER).sum()),
        "oi_premium":   int((oi  * price * CONTRACT_MULTIPLIER).sum()),
        "contracts":    int(len(df)),
    }


def _top3_by_oi(df: pd.DataFrame):
    """
    From a calls or puts DataFrame, return the top-3 contracts ranked by Open Interest (OI).

    Returns
    -------
    sorted_df : pd.DataFrame
        Rows with openInterest > 0, sorted descending. Empty DataFrame when none exist.
        Used downstream for contractSymbol lookups.
    contracts : list of 3 tuples
        Each tuple is (strike, volume, openInterest, impliedVolatility, premium).
        Positions with no data are filled with _OI_EMPTY so callers always get
        exactly 3 entries and never need to bounds-check.
    """
    filtered = df[df["openInterest"] > 0]
    if filtered.empty:
        return pd.DataFrame(), [_OI_EMPTY, _OI_EMPTY, _OI_EMPTY]

    sorted_df = filtered.sort_values("openInterest", ascending=False)
    contracts = []
    for i in range(3):
        if i < len(sorted_df):
            row = sorted_df.iloc[i]
            premium = int(row.openInterest * float(row.lastPrice) * 100)
            contracts.append((
                row.strike,
                row.volume,
                row.openInterest,
                row.impliedVolatility,
                premium,
            ))
        else:
            contracts.append(_OI_EMPTY)

    return sorted_df, contracts


def to_py_tuple(tup):
    """
    Normalise a raw contract tuple into native Python types.
    Accepts (strike, volume, oi, iv) or (strike, volume, oi, iv, premium).
    Returns (float, int, int, float, int), always length 5.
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
        int(vol     or 0),
        int(oi      or 0),
        float(iv    or 0),
        int(premium or 0),
    )


def get_contract_symbol(df: pd.DataFrame, idx: int):
    """Return the contractSymbol string at row `idx`, or None if unavailable."""
    if df is None or df.empty or len(df) <= idx:
        return None
    val = df.iloc[idx].get("contractSymbol")
    return str(val) if pd.notna(val) else None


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

    # // OI-Based Logic — top 3 contracts for calls and puts
    calls_sorted_by_OI, (call_1st, call_2nd, call_3rd) = _top3_by_oi(calls)
    put_options_sorted_by_OI, (put_1st,  put_2nd,  put_3rd) = _top3_by_oi(puts)

    # SUM of option chains 'openInterest'
    call_options_OI_sum = calls.openInterest.sum()
    put_options_OI_sum = puts.openInterest.sum()

    # // Volume-based logic (with IV)
    valid_call_vol = calls[calls.volume > 0]
    valid_put_vol  = puts[puts.volume > 0]

    # calls
    if not valid_call_vol.empty:
        calls_sorted_by_volume = valid_call_vol.sort_values('volume', ascending=False).iloc[0]
        call_last_price  = float(calls_sorted_by_volume.lastPrice)
        call_total_spent = int(call_last_price * 100 * calls_sorted_by_volume.volume)

        call_contract_with_largest_volume = (
            calls_sorted_by_volume.strike,
            calls_sorted_by_volume.volume,
            calls_sorted_by_volume.openInterest,
            calls_sorted_by_volume.impliedVolatility,
            call_total_spent,
        )
        call_bid  = _safe_num(calls_sorted_by_volume, "bid")
        call_ask  = _safe_num(calls_sorted_by_volume, "ask")
        call_last_trade = _last_trade_iso(calls_sorted_by_volume)
    else:
        call_contract_with_largest_volume = (None, 0.0, 0, 0.0, 0)
        call_last_price  = 0.0
        call_total_spent = 0
        call_bid = call_ask = 0.0
        call_last_trade = None

    # puts
    if not valid_put_vol.empty:
        puts_sorted_by_volume = valid_put_vol.sort_values('volume', ascending=False).iloc[0]
        put_last_price  = float(puts_sorted_by_volume.lastPrice)
        put_total_spent = int(put_last_price * 100 * puts_sorted_by_volume.volume)

        put_contract_with_largest_volume = (
            puts_sorted_by_volume.strike,
            puts_sorted_by_volume.volume,
            puts_sorted_by_volume.openInterest,
            puts_sorted_by_volume.impliedVolatility,
            put_total_spent,
        )
        put_bid  = _safe_num(puts_sorted_by_volume, "bid")
        put_ask  = _safe_num(puts_sorted_by_volume, "ask")
        put_last_trade = _last_trade_iso(puts_sorted_by_volume)
    else:
        put_contract_with_largest_volume = (None, 0.0, 0, 0.0, 0)
        put_last_price  = 0.0
        put_total_spent = 0
        put_bid = put_ask = 0.0
        put_last_trade = None

    # SUM of option chains 'volume'
    call_options_volume_sum = int(calls["volume"].sum())
    put_options_volume_sum  = int(puts["volume"].sum())

    # // WHOLE-CHAIN PREMIUM for this expiration ─────────────────────────
    # Sums every strike on each side, rather than only the single largest
    # contract. flow = volume-driven dollars traded; oi = notional value
    # of all open positions. Contract price only — spot is not involved.
    call_totals = _chain_premium_totals(calls)
    put_totals  = _chain_premium_totals(puts)

    # 'Unusual Volume' section
    top_call_volume_to_oi = safe_divide(call_contract_with_largest_volume[1], call_contract_with_largest_volume[2])
    top_put_volume_to_oi  = safe_divide(put_contract_with_largest_volume[1],  put_contract_with_largest_volume[2])

    top_call_volume_to_chainOI = safe_divide(call_contract_with_largest_volume[1], call_options_OI_sum)
    top_put_volume_to_chainOI  = safe_divide(put_contract_with_largest_volume[1],  put_options_OI_sum)

    unusual_call = (top_call_volume_to_oi * 0.75) + (top_call_volume_to_chainOI * 0.25)
    unusual_put  = (top_put_volume_to_oi  * 0.75) + (top_put_volume_to_chainOI  * 0.25)

    # // FINAL DICTIONARY (with IV):
    result = {
        "ticker":          ticker.ticker,
        "expiration_date": expiration_date,

        # Open Interest
        "call_contract_with_largest_OI":     to_py_tuple(call_1st),
        "call_contract_with_2nd_largest_OI": to_py_tuple(call_2nd),
        "call_contract_with_3rd_largest_OI": to_py_tuple(call_3rd),
        "put_contract_with_largest_OI":      to_py_tuple(put_1st),
        "put_contract_with_2nd_largest_OI":  to_py_tuple(put_2nd),
        "put_contract_with_3rd_largest_OI":  to_py_tuple(put_3rd),
        "call_options_OI_sum": int(call_options_OI_sum),
        "put_options_OI_sum":  int(put_options_OI_sum),

        # Volume
        "call_with_the_largest_volume": to_py_tuple(call_contract_with_largest_volume),
        "put_with_the_largest_volume":  to_py_tuple(put_contract_with_largest_volume),
        "call_options_volume_sum": call_options_volume_sum,
        "put_options_volume_sum":  put_options_volume_sum,

        # Unusual Report
        "call_unusualness":  interpret_unusualness(unusual_call),
        "put_unusualness":   interpret_unusualness(unusual_put),
        "call_last_price":   call_last_price,
        "call_total_spent":  call_total_spent,
        "put_last_price":    put_last_price,
        "put_total_spent":   put_total_spent,

        # Quote + last-trade context for the two selected contracts. Lets
        # any premium figure be audited after the fact, and separates real
        # current-session flow from a carried-over quote.
        "call_bid_vol":        call_bid,
        "call_ask_vol":        call_ask,
        "call_lastTrade_vol":  call_last_trade,
        "put_bid_vol":         put_bid,
        "put_ask_vol":         put_ask,
        "put_lastTrade_vol":   put_last_trade,

        # Whole-chain premium totals for this expiration
        "call_chain_flow_premium": call_totals["flow_premium"],
        "call_chain_oi_premium":   call_totals["oi_premium"],
        "put_chain_flow_premium":  put_totals["flow_premium"],
        "put_chain_oi_premium":    put_totals["oi_premium"],
        "call_chain_contracts":    call_totals["contracts"],
        "put_chain_contracts":     put_totals["contracts"],

        # Store raw dataframes for OTM premium processing
        "_calls_df": calls,
        "_puts_df":  puts,

        # Contract Symbols
        "call_contractSymbol_OI":     get_contract_symbol(calls_sorted_by_OI,       0),
        "call_contractSymbol_OI_2nd": get_contract_symbol(calls_sorted_by_OI,       1),
        "call_contractSymbol_OI_3rd": get_contract_symbol(calls_sorted_by_OI,       2),
        "put_contractSymbol_OI":      get_contract_symbol(put_options_sorted_by_OI,  0),
        "put_contractSymbol_OI_2nd":  get_contract_symbol(put_options_sorted_by_OI,  1),
        "put_contractSymbol_OI_3rd":  get_contract_symbol(put_options_sorted_by_OI,  2),
    }

    return result


########################################################################################################################

def main():
    from option_project_x.upsert_options import (
        upsert_rows,
        upsert_unusual_report,
        upsert_market_structure,
        upsert_snapshot_diff,
    )

    # ── DIFF: find and load the previous snapshot into memory ────────────────
    # Loads call_OI_sum and put_OI_sum for every (ticker, expiration_date) from
    # the previous DB file. Cost: one read at startup (~200ms). Zero I/O per ticker.

    prev_db_path = None
    prev_oi = {}   # (ticker, expiration_date) → {"call_oi": int, "put_oi": int, "spot": float}

    prev_candidates = sorted(
        [
            p for p in Path(".").glob("options_*.db")
            if DIFF_TS_RE.match(p.name)
            and str(p.resolve()) != SQLITE_DB_FILE
        ],
        key=lambda p: DIFF_TS_RE.match(p.name).group(1),
    )

    if prev_candidates:
        prev_db_path = prev_candidates[-1]
        logger.info(f"[DIFF] Previous snapshot: {prev_db_path.name}")
        try:
            with sqlite3.connect(str(prev_db_path)) as pc:
                oc_df = pd.read_sql_query(
                    "SELECT ticker, expiration_date, spot_price, call_OI_sum, put_OI_sum FROM option_chain",
                    pc,
                )
                for _, r in oc_df.iterrows():
                    prev_oi[(r["ticker"], r["expiration_date"])] = {
                        "call_oi": int(r["call_OI_sum"] or 0),
                        "put_oi":  int(r["put_OI_sum"]  or 0),
                        "spot":    float(r["spot_price"] or 0),
                    }
            logger.info(f"[DIFF] Loaded {len(prev_oi)} OI rows from prev snapshot")
        except Exception as load_err:
            logger.warning(f"[DIFF] Could not load prev snapshot: {load_err}")
            prev_db_path = None
    else:
        logger.info("[DIFF] No previous snapshot found — diff will be skipped this run")

    # Today's date used for DTE calculation — computed once, not per-expiry
    today = _date.today()

    # ── Load & flatten tickers.json ──────────────────────────────────────────
    with open(TICKERS_FILE) as f:
        raw = json.load(f)

    all_tickers = [
        {
            "symbol":    t["symbol"],
            "full_name": t["full_name"],
            "sector":    sector,
            "industry":  industry,
        }
        for sector, inds in raw.items()
        for industry, ts in inds.items()
        for t in ts
    ]

    # ── Main ingest loop ─────────────────────────────────────────────────────
    options_dictionary = []
    unusual_volume_report = []

    for info in all_tickers:
        sym = info["symbol"]
        logger.info(f"Starting {sym}")
        ticker = yf.Ticker(sym)

        # Get spot price once (used for all expirations of this ticker)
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

        # 1) Pull every expiration
        for exp in expirations:
            row = pull_option_chain(ticker, exp)
            if not row:
                continue

            # Inject metadata
            row.update({
                "ticker":    sym,
                "sector":    info["sector"],
                "industry":  info["industry"],
                "spot_price": float(spot_price),
            })

            # OTM premium totals — computed here where spot_price is known
            # Premium = OI * lastPrice * 100  (dollar value of open interest)
            calls_df = row.get("_calls_df")
            puts_df = row.get("_puts_df")
            if calls_df is not None and puts_df is not None:
                # spot_price is used ONLY to classify which strikes are OTM.
                # It never enters the premium arithmetic itself, which is
                # openInterest x CONTRACT lastPrice x 100.
                sp = float(spot_price)
                c = calls_df.copy()
                p = puts_df.copy()
                c["_prem"] = c["openInterest"] * c["lastPrice"].fillna(0) * CONTRACT_MULTIPLIER
                p["_prem"] = p["openInterest"] * p["lastPrice"].fillna(0) * CONTRACT_MULTIPLIER
                row["otm_call_premium_total"] = int(c.loc[c["strike"] > sp, "_prem"].sum())
                row["otm_put_premium_total"] = int(p.loc[p["strike"] < sp, "_prem"].sum())
            else:
                row["otm_call_premium_total"] = 0
                row["otm_put_premium_total"] = 0

            # Drop the raw frames unconditionally. Previously this only ran
            # in the else-branch, so on every successful expiry two full
            # DataFrames stayed attached to the row and were accumulated in
            # options_dictionary for the entire run.
            row.pop("_calls_df", None)
            row.pop("_puts_df", None)

            rows_this_ticker.append(row)

            # 2) Build unusual-volume rows
            if row["call_unusualness"] in UNUSUAL_THRESHOLDS:
                unusual_this_ticker.append({
                    "ticker": sym,
                    **{k: row[k] for k in ("sector", "industry")},
                    "expiration_date": exp,
                    "side": "call",
                    **dict(zip(
                        ["strike", "volume", "openInterest"],
                        row["call_with_the_largest_volume"][:3]
                    )),
                    "unusualness": row["call_unusualness"],
                    "total_spent": row["call_total_spent"],
                    "last_price":  row["call_last_price"],
                    "bid":         row["call_bid_vol"],
                    "ask":         row["call_ask_vol"],
                    "last_trade_date": row["call_lastTrade_vol"],
                })
            if row["put_unusualness"] in UNUSUAL_THRESHOLDS:
                unusual_this_ticker.append({
                    "ticker": sym,
                    **{k: row[k] for k in ("sector", "industry")},
                    "expiration_date": exp,
                    "side": "put",
                    **dict(zip(
                        ["strike", "volume", "openInterest"],
                        row["put_with_the_largest_volume"][:3]
                    )),
                    "unusualness": row["put_unusualness"],
                    "total_spent": row["put_total_spent"],
                    "last_price":  row["put_last_price"],
                    "bid":         row["put_bid_vol"],
                    "ask":         row["put_ask_vol"],
                    "last_trade_date": row["put_lastTrade_vol"],
                })

        # 3) Keep for in-memory lists
        options_dictionary.extend(rows_this_ticker)
        unusual_volume_report.extend(unusual_this_ticker)

        # 4) Write as you go (survives crashes mid-run)
        if rows_this_ticker:
            upsert_rows(rows_this_ticker)
        if unusual_this_ticker:
            upsert_unusual_report(unusual_this_ticker)

        # ── Compute & upsert Market Structure for this ticker ─────────────────
        conn = sqlite3.connect(SQLITE_DB_FILE)
        df_ms = pd.read_sql_query(
            """
            SELECT
              expiration_date,
              call_strike_OI  AS max_call_strike,
              put_strike_OI   AS max_put_strike,
              call_OI_OI      AS max_call_oi,
              put_OI_OI       AS max_put_oi,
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
            # Strip tz, normalize to midnight
            df_ms["expiration_date"] = (
                df_ms["expiration_date"]
                .dt.tz_localize(None)
                .dt.normalize()
            )

            # Days-to-expiry
            df_ms["days_to_expiry"] = df_ms["expiration_date"].dt.date.map(
                lambda exp: (exp - today).days
            )
            df_ms = df_ms[df_ms["days_to_expiry"] >= 0]

            # Mid-strike vs spot & pct_diff
            df_ms["mid_strike"] = (df_ms["max_call_strike"] + df_ms["max_put_strike"]) / 2
            try:
                df_ms = df_ms.dropna(subset=["mid_strike"])
                df_ms["pct_diff"] = df_ms["mid_strike"] / spot_price - 1
                # Filter ±30% only if it exists in the first place
                df_ms = df_ms[df_ms["pct_diff"].abs() >= OTM_THRESHOLD]
            except Exception:
                # Couldn't get price → nothing to process for this ticker
                df_ms = df_ms.iloc[0:0]

        if not df_ms.empty:
            # Bullish / bearish
            df_ms["structure"] = df_ms["pct_diff"].apply(
                lambda x: "BULLISH" if x > 0 else "BEARISH"
            )
            # Avg OI
            df_ms["avg_oi"] = (df_ms["max_call_oi"] + df_ms["max_put_oi"]) / 2

            # Pairedness
            df_ms["pairedness"] = df_ms.apply(
                lambda r: (
                    min(r["max_call_strike"], r["max_put_strike"])
                    / max(r["max_call_strike"], r["max_put_strike"])
                ) if (r["max_call_strike"] and r["max_put_strike"]) else 0,
                axis=1
            )

            # Final score
            df_ms["final_score"] = (
                df_ms["pct_diff"].abs() * df_ms["avg_oi"]
                * (1 + df_ms["days_to_expiry"] / 365)
            ) * (1 + df_ms["pairedness"])

            # Pick top row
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


        # Runs after the market structure upsert. One row per expiry that also
        # existed in the previous snapshot (new expiries are skipped — no delta yet).
        #
        # DTE is computed directly from the expiration date string so it is always
        # populated, regardless of whether the expiry passed the OTM_THRESHOLD
        # filter used by market structure.

        if prev_db_path is not None and rows_this_ticker:
            now_iso = datetime.now().isoformat(timespec="seconds")
            prev_db_name = prev_db_path.name
            curr_db_name = os.path.basename(SQLITE_DB_FILE)

            diff_rows = []
            for oc_row in rows_this_ticker:
                exp = oc_row["expiration_date"]
                prev_rec = prev_oi.get((sym, exp))
                if prev_rec is None:
                    continue  # expiry not in prev snapshot — no meaningful delta

                # DTE: always derived directly from the expiration string,
                # independent of any OTM filter — fixes the missing-DTE bug.
                try:
                    dte = (pd.Timestamp(exp).date() - today).days
                    dte = int(dte) if dte >= 0 else None
                except Exception:
                    dte = None

                sp_prev = prev_rec["spot"]
                sp_curr = float(oc_row.get("spot_price") or 0)
                spot_chg = round(((sp_curr / sp_prev) - 1.0) * 100, 4) if sp_prev else 0.0

                coi_prev = prev_rec["call_oi"]
                coi_curr = int(oc_row["call_options_OI_sum"])
                poi_prev = prev_rec["put_oi"]
                poi_curr = int(oc_row["put_options_OI_sum"])

                diff_rows.append({
                    "ticker":          sym,
                    "expiration_date": exp,
                    "sector":          oc_row["sector"],
                    "industry":        oc_row["industry"],
                    "days_to_expiry":  dte,
                    "snapshot_prev":   prev_db_name,
                    "snapshot_curr":   curr_db_name,
                    "computed_at":     now_iso,
                    "spot_prev":       sp_prev,
                    "spot_curr":       sp_curr,
                    "spot_chg_pct":    spot_chg,
                    "call_oi_prev":    coi_prev,
                    "call_oi_curr":    coi_curr,
                    "call_oi_delta":   coi_curr - coi_prev,
                    "put_oi_prev":     poi_prev,
                    "put_oi_curr":     poi_curr,
                    "put_oi_delta":    poi_curr - poi_prev,
                })

            if diff_rows:
                upsert_snapshot_diff(diff_rows)
                logger.debug(f"[DIFF] Wrote {len(diff_rows)} OI diff rows for {sym}")

        logger.info(
            f"Finished {sym}: {len(rows_this_ticker)} rows / {len(unusual_this_ticker)} unusual"
        )
        time.sleep(0.60)

    # ── Post-run cleanup ─────────────────────────────────────────────────────
    cleanup_old_db_archives(SQLITE_DB_FILE)
    logger.info(f"Archive cleanup complete. Keeping: {os.path.basename(SQLITE_DB_FILE)}")


########################################################################################################################

if __name__ == "__main__":
    main()