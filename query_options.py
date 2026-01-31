# File: option_project_x/query_options.py
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import sqlite3
import time
import numpy as np
import pandas as pd

########################################################################################################################
# // INITIAL SETUP AND HELPER FUNCTIONS

# // Option Chain Data Source -- yfinance:
import yfinance as yf

# // 'Source of Truth' for tickers -- sectors/industries/tickers:
TICKERS_FILE = 'tickers.json'

# // SQLiteDB File (/local) -- option chain data is stored here:
SQLITE_DB_FILE = os.path.abspath("options.db")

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


# // Divide-against-zero-helper
def safe_divide(n: float, d: float) -> float:
    if n is None or d is None or d == 0 or np.isnan(n) or np.isnan(d):
        return 0.0
    return n / d


# // gives ranks&labels to describe the volume > OI ratio of particular option contracts
def interpret_unusualness(r: float) -> str:
    # treat non-finite or non-positive as not unusual
    if r is None or not np.isfinite(r) or r <= 0:
        return "unranked"
    if r <= 2.0:
        return "unranked"
    if r <= 3.0:
        return "unranked"
    if r <= 4.0:
        return "unranked"
    if r <= 5.0:
        return "4-5x"
    if r <= 7.0:
        return "5-7x"
    if r <= 10.0:
        return "7-10x"
    if r <= 20.0:
        return "10-20x"
    if r <= 40.0:
        return "20-40x"
    if r <= 60.0:
        return "40-60x"
    return "60x"


# // used for 'unusual volume report' downstream, which is then used in the dash page 'unusual.py'
UNUSUAL_THRESHOLDS = {"5-7x", "7-10x", "10-20x", "20-40x", "40-60x", "60x"}

# // used for 'market structure report' downstream, which is then used in the dash page 'market_structure.py'
OTM_THRESHOLD = 0.30  # -- ±30% OTM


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

    # // OI‑Based Logic -->
    call_OI = calls[calls.openInterest > 0]
    put_OI = puts[puts.openInterest > 0]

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
            calls_sorted_by_OI.iloc[0].impliedVolatility,  # IV
            call_1st_premium  # PREMIUM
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
            put_options_sorted_by_OI.iloc[0].impliedVolatility,  # IV
            put_1st_premium  # PREMIUM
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

    # // Volume‑based logic (NOW WITH IV)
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
            call_total_spent,  # <-- 5th element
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
            put_total_spent,  # <-- 5th element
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

    # Small helper for converting data types (NOW HANDLES 4-TUPLES)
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
    }

    return result


# ── load & flatten tickers.json ──
with open("tickers.json") as f:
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


def already_done_tickers():
    conn = sqlite3.connect("options.db")
    try:
        df = pd.read_sql_query("SELECT DISTINCT ticker FROM option_chain", conn)
        done = set(df["ticker"])
    except Exception as e:
        # if the table doesn't exist yet, treat it as "no tickers done"
        done = set()
    finally:
        conn.close()
    return done


# expose for orchestrator
options_dictionary = []
unusual_volume_report = []
gex_report_list = []  # NEW

done = already_done_tickers()
all_symbols = {info["symbol"] for info in all_tickers}

# if we've already ingested every symbol, start fresh
if done >= all_symbols:
    logger.info("✅ All tickers already ingested—resetting to start over.")
    done.clear()

for info in all_tickers:
    sym = info["symbol"]
    if sym in done:
        logger.info(f"Skipping {sym}, already in DB")
        continue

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
    gex_this_ticker = []  # NEW

    # 1) pull every expiration
    for exp in expirations:
        row = pull_option_chain(ticker, exp)
        if not row:
            continue

        # inject metadata
        row.update({
            "ticker": sym,
            "sector": info["sector"],
            "industry": info["industry"]
        })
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

        # 3) NEW: Calculate GEX for this expiration
        try:
            from scripts.GEX_model import process_ticker_gex_from_dataframes

            gex_data = process_ticker_gex_from_dataframes(
                ticker_symbol=sym,
                calls_df=row["_calls_df"],
                puts_df=row["_puts_df"],
                spot_price=spot_price,
                expiration_date=exp
            )

            # Add metadata
            gex_data.update({
                "sector": info["sector"],
                "industry": info["industry"]
            })

            gex_this_ticker.append(gex_data)

        except Exception as e:
            logger.error(f"GEX calculation failed for {sym} @ {exp}: {e}", exc_info=True)

    # 4) keep for in‑memory lists
    options_dictionary.extend(rows_this_ticker)
    unusual_volume_report.extend(unusual_this_ticker)
    gex_report_list.extend(gex_this_ticker)  # NEW

    # 5) write as you go (survives crashes mid‑run)
    if rows_this_ticker:
        from upsert_options import upsert_rows

        upsert_rows(rows_this_ticker)
    if unusual_this_ticker:
        from upsert_options import upsert_unusual_report

        upsert_unusual_report(unusual_this_ticker)
    if gex_this_ticker:  # NEW
        from upsert_options import upsert_gex_report

        upsert_gex_report(gex_this_ticker)

    # ─── compute & upsert Market Structure for this ticker ───
    from upsert_options import upsert_market_structure

    conn = sqlite3.connect("options.db")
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

        # ─── NEW: Combine Market Structure + GEX → Ranked Plays ───
        # Find matching GEX data for this expiration
        matching_gex = [g for g in gex_this_ticker if g["expiration_date"] == ms_row["expiration_date"]]

        if matching_gex:
            from scripts.GEX_model import calculate_gex_score
            from upsert_options import upsert_gex_ranked_plays

            gex_scored = calculate_gex_score(
                gex_data=matching_gex[0],
                market_structure_data={
                    'max_call_strike': top["max_call_strike"].iloc[0],
                    'max_put_strike': top["max_put_strike"].iloc[0],
                    'final_score': ms_row["final_score"],
                    'avg_oi': ms_row["avg_oi"],
                    'structure': ms_row["structure"],
                }
            )

            upsert_gex_ranked_plays([gex_scored])

    logger.info(
        f"Finished {sym}: {len(rows_this_ticker)} rows / {len(unusual_this_ticker)} unusual / {len(gex_this_ticker)} GEX")
    time.sleep(0.72)
