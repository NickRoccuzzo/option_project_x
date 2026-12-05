# File: option_project_x/scripts/live_query.py
"""
Live querying module for fetching option chain data directly from yfinance.
Designed to work seamlessly with existing visualization functions.
"""

import logging
import time
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf
from typing import Optional, Tuple
from option_project_x.scripts.option_history_scraper import scrape_option_history_table
from option_project_x.themes.app_theme import ThemeColors, Fonts

logger = logging.getLogger(__name__)

# ── BTO/STO flow scan config -- see scan_btso_flow() docstring for the
# full "why" (ported from the retired chain_flow_scanner.py standalone
# page). All four hardcapped, not user-adjustable, on purpose.
OHLCV_DB = Path(r"C:\Users\DEFAULT.DESKTOP-30IV20T\PycharmProjects\pythonProject\option_project_x\OHLCV.db")  # <- fill in, same file used elsewhere
FLOW_MAX_CANDIDATES_PER_SIDE = 10
FLOW_MIN_OI = 5000
FLOW_PRICE_WINDOW = "12mo"
FLOW_NEAR_THRESH = 0.40
FLOW_FETCH_DELAY_SECONDS = 0.5

def replace_zeros_with_none(series: pd.Series) -> pd.Series:
    """Replace zero values with None so Plotly skips them in line plots."""
    return series.replace(0, None)



def safe_divide(n: float, d: float) -> float:
    """Safe division helper to avoid divide-by-zero errors."""
    if n is None or d is None or d == 0 or np.isnan(n) or np.isnan(d):
        return 0.0
    return n / d


def fetch_raw_live_chain(symbol: str) -> pd.DataFrame:
    """The single source of truth for a ticker's live option chain: one
    network call per expiry (not per contract), every strike on both
    sides. Everything else in this module -- the base chart's top-2
    summary, the chain-wide totals/top-3 annotations, and BTO/STO flow
    candidates -- derives from ONE call to this rather than each doing
    its own separate full-chain fetch. (Before this refactor,
    make_live_option_chain_figure alone made two full passes over every
    expiry -- one via get_live_option_data, one via get_live_chain_summary
    -- for what's conceptually a single "get me this ticker's chain"
    operation. Adding BTO/STO scoring as a third separate fetch would have
    made that three.)
    """
    symbol = symbol.strip().upper()
    try:
        ticker = yf.Ticker(symbol)
        expirations = ticker.options
    except Exception as e:
        logger.error(f"Could not fetch expiries for {symbol}: {e}")
        return pd.DataFrame()
    if not expirations:
        return pd.DataFrame()

    rows = []
    for exp in expirations:
        try:
            chain = ticker.option_chain(exp)
        except Exception as e:
            logger.warning(f"Skipping {symbol} {exp}: {e}")
            continue
        if chain is None or chain.calls is None or chain.puts is None:
            continue
        for side, df in [("call", chain.calls), ("put", chain.puts)]:
            if df is None or df.empty:
                continue
            cols = [c for c in ["contractSymbol", "strike", "volume", "openInterest", "lastPrice"] if c in df.columns]
            sub = df[cols].copy()
            sub["side"] = side
            sub["expiration_date"] = exp
            rows.append(sub)

    if not rows:
        return pd.DataFrame()
    out = pd.concat(rows, ignore_index=True)
    for col in ["volume", "openInterest", "lastPrice"]:
        if col in out.columns:
            out[col] = out[col].fillna(0)
    out["expiration_date"] = pd.to_datetime(out["expiration_date"]).dt.normalize()
    return out


def get_live_option_data(symbol: str, raw_df: pd.DataFrame = None) -> Tuple[Optional[pd.DataFrame], Optional[str]]:
    """
    Top-2-by-OI-per-side summary for each expiry, one row per expiration
    date. Same output shape as before this refactor -- just derived from
    a shared fetch_raw_live_chain() call instead of doing its own.

    Pass raw_df explicitly if you already have it (e.g. from
    make_live_option_chain_figure or a BTO/STO scan) to skip re-fetching.
    If not provided, fetches it fresh -- so any existing caller that calls
    this directly with just a symbol keeps working exactly as before.

    Returns:
        (DataFrame, error_message) where DataFrame has columns matching SQLite/live graph needs:
        - expiration_date
        - call_strike_OI, call_volume_OI, call_OI_OI
        - call_strike_OI_2nd, call_OI_OI_2nd
        - put_strike_OI, put_volume_OI, put_OI_OI
        - put_strike_OI_2nd, put_OI_OI_2nd
        - call_OI_sum, put_OI_sum
        - call_premium_OI, call_premium_OI_2nd
        - put_premium_OI, put_premium_OI_2nd
        - call_contractSymbol_OI, call_contractSymbol_OI_2nd
        - put_contractSymbol_OI, put_contractSymbol_OI_2nd

        If error occurs, returns (None, error_message)
    """
    symbol = symbol.strip().upper()

    if raw_df is None:
        raw_df = fetch_raw_live_chain(symbol)
    if raw_df is None or raw_df.empty:
        return None, f"No options available for {symbol}"

    rows = []
    for exp, g in raw_df.groupby("expiration_date"):
        calls = g[g["side"] == "call"]
        puts = g[g["side"] == "put"]
        call_OI = calls[calls.openInterest > 0]
        put_OI = puts[puts.openInterest > 0]

        call_strike_OI, call_volume_OI, call_OI_OI, call_premium_OI = 0.0, 0, 0, 0
        call_contractSymbol_OI = None
        call_strike_OI_2nd, call_OI_OI_2nd, call_premium_OI_2nd = 0.0, 0, 0
        call_contractSymbol_OI_2nd = None

        put_strike_OI, put_volume_OI, put_OI_OI, put_premium_OI = 0.0, 0, 0, 0
        put_contractSymbol_OI = None
        put_strike_OI_2nd, put_OI_OI_2nd, put_premium_OI_2nd = 0.0, 0, 0
        put_contractSymbol_OI_2nd = None

        if not call_OI.empty:
            calls_sorted = call_OI.sort_values('openInterest', ascending=False)
            r0 = calls_sorted.iloc[0]
            call_strike_OI = float(r0.strike)
            call_volume_OI = int(r0.volume)
            call_OI_OI = int(r0.openInterest)
            call_premium_OI = int(r0.openInterest * float(r0.lastPrice) * 100)
            call_contractSymbol_OI = str(r0.contractSymbol)
            if len(calls_sorted) > 1:
                r1 = calls_sorted.iloc[1]
                call_strike_OI_2nd = float(r1.strike)
                call_OI_OI_2nd = int(r1.openInterest)
                call_premium_OI_2nd = int(r1.openInterest * float(r1.lastPrice) * 100)
                call_contractSymbol_OI_2nd = str(r1.contractSymbol)

        if not put_OI.empty:
            puts_sorted = put_OI.sort_values('openInterest', ascending=False)
            r0 = puts_sorted.iloc[0]
            put_strike_OI = float(r0.strike)
            put_volume_OI = int(r0.volume)
            put_OI_OI = int(r0.openInterest)
            put_premium_OI = int(r0.openInterest * float(r0.lastPrice) * 100)
            put_contractSymbol_OI = str(r0.contractSymbol)
            if len(puts_sorted) > 1:
                r1 = puts_sorted.iloc[1]
                put_strike_OI_2nd = float(r1.strike)
                put_OI_OI_2nd = int(r1.openInterest)
                put_premium_OI_2nd = int(r1.openInterest * float(r1.lastPrice) * 100)
                put_contractSymbol_OI_2nd = str(r1.contractSymbol)

        rows.append({
            'expiration_date': exp,

            'call_strike_OI': call_strike_OI,
            'call_volume_OI': call_volume_OI,
            'call_OI_OI': call_OI_OI,
            'call_premium_OI': call_premium_OI,
            'call_contractSymbol_OI': call_contractSymbol_OI,

            'call_strike_OI_2nd': call_strike_OI_2nd,
            'call_OI_OI_2nd': call_OI_OI_2nd,
            'call_premium_OI_2nd': call_premium_OI_2nd,
            'call_contractSymbol_OI_2nd': call_contractSymbol_OI_2nd,

            'put_strike_OI': put_strike_OI,
            'put_volume_OI': put_volume_OI,
            'put_OI_OI': put_OI_OI,
            'put_premium_OI': put_premium_OI,
            'put_contractSymbol_OI': put_contractSymbol_OI,

            'put_strike_OI_2nd': put_strike_OI_2nd,
            'put_OI_OI_2nd': put_OI_OI_2nd,
            'put_premium_OI_2nd': put_premium_OI_2nd,
            'put_contractSymbol_OI_2nd': put_contractSymbol_OI_2nd,

            'call_OI_sum': int(calls.openInterest.sum()),
            'put_OI_sum': int(puts.openInterest.sum()),
        })

    if not rows:
        return None, f"No valid option data found for {symbol}"

    df = pd.DataFrame(rows)
    df['expiration_date'] = pd.to_datetime(df['expiration_date']).dt.normalize()

    return df, None


def get_live_unusual_volume(symbol: str) -> Tuple[Optional[pd.DataFrame], Optional[str]]:
    """
    Compute unusual volume data live for a given ticker.

    Returns DataFrame with columns:
    - expiration_date, side, strike, volume, openInterest
    """
    symbol = symbol.strip().upper()

    try:
        ticker = yf.Ticker(symbol)
        expirations = ticker.options

        if not expirations:
            return None, f"No options available for {symbol}"

    except Exception as e:
        return None, f"Error: {str(e)}"

    unusual_rows = []

    for exp in expirations:
        try:
            chain = ticker.option_chain(exp)
            if chain is None:
                continue

            calls = chain.calls.copy()
            puts = chain.puts.copy()

            calls[['volume', 'openInterest']] = calls[['volume', 'openInterest']].fillna(0)
            puts[['volume', 'openInterest']] = puts[['volume', 'openInterest']].fillna(0)

            # Find highest volume contracts
            call_vol = calls[calls.volume > 0]
            put_vol = puts[puts.volume > 0]

            # Process calls
            if not call_vol.empty:
                max_call = call_vol.sort_values('volume', ascending=False).iloc[0]
                vol_to_oi = safe_divide(max_call.volume, max_call.openInterest)

                # Consider unusual if vol/OI > 4x
                if vol_to_oi > 4.0:
                    unusual_rows.append({
                        'expiration_date': exp,
                        'side': 'call',
                        'strike': float(max_call.strike),
                        'volume': int(max_call.volume),
                        'openInterest': int(max_call.openInterest),
                        'total_spent': int(float(max_call.lastPrice) * 100 * max_call.volume)
                    })

            # Process puts
            if not put_vol.empty:
                max_put = put_vol.sort_values('volume', ascending=False).iloc[0]
                vol_to_oi = safe_divide(max_put.volume, max_put.openInterest)

                if vol_to_oi > 4.0:
                    unusual_rows.append({
                        'expiration_date': exp,
                        'side': 'put',
                        'strike': float(max_put.strike),
                        'volume': int(max_put.volume),
                        'openInterest': int(max_put.openInterest),
                        'total_spent': int(float(max_put.lastPrice) * 100 * max_put.volume)
                    })

        except Exception as e:
            logger.warning(f"Error processing {exp}: {e}")
            continue

    if not unusual_rows:
        return pd.DataFrame(), None  # Return empty DF, not an error

    df = pd.DataFrame(unusual_rows)
    df['expiration_date'] = pd.to_datetime(df['expiration_date']).dt.normalize()

    return df, None


def format_volume_compact(value: int) -> str:
    """Format volume/OI as compact string: 1.2K, 45K, 2.1M"""
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M".replace('.0M', 'M')
    elif value >= 1_000:
        return f"{value / 1_000:.1f}K".replace('.0K', 'K')
    else:
        return str(value)


def format_money_compact(value: float) -> str:
    """Format money as compact string: $1.2M, $45K, $832"""
    if value >= 1_000_000:
        return f"${value / 1_000_000:.1f}M".replace('.0M', 'M')
    elif value >= 1_000:
        return f"${value / 1_000:.1f}K".replace('.0K', 'K')
    else:
        return f"${int(value)}"


def get_live_chain_summary(symbol: str, raw_df: pd.DataFrame = None) -> dict:
    """
    Total volume and premium spent across all expirations, plus the top-3
    contracts by volume chain-wide. Same output shape as before this
    refactor -- derived from a shared fetch_raw_live_chain() call instead
    of doing its own separate full-chain fetch.
    """
    symbol = symbol.strip().upper()
    empty_summary = {
        'call_volume_total': 0, 'put_volume_total': 0,
        'call_spent_total': 0, 'put_spent_total': 0,
        'top_volume_contracts': []
    }

    if raw_df is None:
        raw_df = fetch_raw_live_chain(symbol)
    if raw_df is None or raw_df.empty:
        return empty_summary

    df = raw_df.copy()
    df['spent'] = df['volume'] * df['lastPrice'] * 100

    call_volume_total = int(df.loc[df['side'] == 'call', 'volume'].sum())
    put_volume_total = int(df.loc[df['side'] == 'put', 'volume'].sum())
    call_spent_total = int(df.loc[df['side'] == 'call', 'spent'].sum())
    put_spent_total = int(df.loc[df['side'] == 'put', 'spent'].sum())

    active = df[df['volume'] > 0].sort_values('volume', ascending=False).head(3)
    top_3 = [
        {
            'expiration': r.expiration_date, 'side': r.side.upper(),
            'strike': float(r.strike), 'volume': int(r.volume), 'spent': int(r.spent),
        }
        for r in active.itertuples()
    ]

    return {
        'call_volume_total': call_volume_total, 'put_volume_total': put_volume_total,
        'call_spent_total': call_spent_total, 'put_spent_total': put_spent_total,
        'top_volume_contracts': top_3,
    }

def select_flow_candidates(raw_chain: pd.DataFrame, max_per_side: int = FLOW_MAX_CANDIDATES_PER_SIDE,
                            min_oi: int = FLOW_MIN_OI) -> pd.DataFrame:
    """Top-N contracts by CURRENT open interest, per side, across the
    WHOLE chain (not per-expiry) -- the safety valve on how many
    per-contract history calls scan_btso_flow() below will make."""
    if raw_chain is None or raw_chain.empty:
        return pd.DataFrame()
    eligible = raw_chain[raw_chain["openInterest"] >= min_oi]
    out = []
    for side in ["call", "put"]:
        sub = eligible[eligible["side"] == side].sort_values("openInterest", ascending=False).head(max_per_side)
        out.append(sub)
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def price_percentile_history(ticker: str, ohlcv_db: Path = None, windows: dict = None) -> pd.DataFrame:
    """For every trading day, where does that day's close sit within its
    own trailing window? 0.0 = at the window's low, 1.0 = at the high.
    No lookahead -- only uses data up to and including that day. Reads
    your LOCAL OHLCV.db, not a live fetch -- you already have this data,
    no reason to hit the network for it twice."""
    ohlcv_db = ohlcv_db or OHLCV_DB  # read the module global at call time, not def time
    windows = windows or {"1mo": 21, "3mo": 63, "12mo": 252}
    with sqlite3.connect(str(ohlcv_db)) as conn:
        df = pd.read_sql_query(
            "SELECT date, close FROM ohlcv WHERE symbol = ? ORDER BY date",
            conn, params=[ticker], parse_dates=["date"],
        )
    if df.empty:
        return df
    for label, w in windows.items():
        roll_min = df["close"].rolling(window=w, min_periods=max(5, w // 4)).min()
        roll_max = df["close"].rolling(window=w, min_periods=max(5, w // 4)).max()
        df[f"pctile_{label}"] = (df["close"] - roll_min) / (roll_max - roll_min).replace(0, np.nan)
    df["alltime_min"] = df["close"].cummin()
    df["alltime_max"] = df["close"].cummax()
    df["pctile_alltime"] = (df["close"] - df["alltime_min"]) / (df["alltime_max"] - df["alltime_min"]).replace(0, np.nan)
    return df


def score_contract_flow(contract_hist: pd.DataFrame, price_pctile: pd.DataFrame, window: str) -> float | None:
    """Volume-weighted average price-percentile this contract traded at.
    contract_hist: Date, Volume (shape of scrape_option_history_table's
    history_df)."""
    if contract_hist is None or contract_hist.empty or price_pctile is None or price_pctile.empty:
        return None
    merged = contract_hist.merge(
        price_pctile[["date", f"pctile_{window}"]], left_on="Date", right_on="date", how="left"
    )
    merged = merged.dropna(subset=[f"pctile_{window}", "Volume"])
    if merged.empty or merged["Volume"].sum() == 0:
        return None
    return float((merged[f"pctile_{window}"] * merged["Volume"]).sum() / merged["Volume"].sum())


def classify_flow(side: str, score: float | None, near_thresh: float = FLOW_NEAR_THRESH) -> str:
    """THE 2x2 THIS ANSWERS:
                        Volume near LOWS              Volume near HIGHS
        Calls   BTO-likely -> bullish long      STO-likely -> call-writing,
                                                 distribution not conviction
        Puts    STO-likely -> bullish-leaning   BTO-likely -> bearish long /
                (cash-secured puts)             hedging conviction
    Nothing in options data discloses BTO vs STO directly -- this infers
    it from where in the underlying's own price history the contract's
    volume actually occurred."""
    if score is None:
        return "Insufficient data"
    if side == "call":
        if score <= near_thresh:
            return "Confirmed bullish (BTO-likely)"
        if score >= 1 - near_thresh:
            return "Suspected call-writing"
        return "Mixed"
    else:
        if score >= 1 - near_thresh:
            return "Confirmed bearish (BTO-likely)"
        if score <= near_thresh:
            return "Suspected put-writing"
        return "Mixed"


FLOW_CLASS_COLORS = {
    "Confirmed bullish (BTO-likely)": ThemeColors.BULL_TEXT,
    "Confirmed bearish (BTO-likely)": ThemeColors.BEAR_TEXT,
    "Suspected call-writing": ThemeColors.HIGHLIGHT,
    "Suspected put-writing": ThemeColors.HIGHLIGHT,
    "Mixed": ThemeColors.FLOW_MIXED,
    "Insufficient data": ThemeColors.FLOW_NO_DATA,
    "No trading history found (possibly stale)": ThemeColors.FLOW_NO_DATA,
}


def scan_btso_flow(symbol: str, raw_chain: pd.DataFrame) -> dict:
    """The expensive stage: one scrape_option_history_table() network call
    PER CANDIDATE CONTRACT (hardcapped at FLOW_MAX_CANDIDATES_PER_SIDE per
    side -- 4 calls + 4 puts = 8 calls, plus a small delay between each to
    stay rate-limit-friendly). Takes raw_chain that's ALREADY been fetched
    (by make_live_option_chain_figure or the caller) -- does NOT re-fetch
    the chain itself, only the per-contract history on top of it.

    Returns per-contract results + an OI-weighted verdict per side. See
    classify_flow() for what the classification actually means and
    scan_btso_flow's caller (market_structure.py) for how it gets
    overlaid onto the already-rendered chart via add_btso_markers().
    """
    symbol = symbol.strip().upper()
    candidates = select_flow_candidates(raw_chain)
    if candidates.empty:
        return {"error": f"No contracts with OI >= {FLOW_MIN_OI:,} found for {symbol}."}

    price_pctile = price_percentile_history(symbol)
    if price_pctile.empty:
        return {"error": f"No local OHLCV history found for {symbol} -- can't compute price levels."}

    results = []
    for _, row in candidates.iterrows():
        contract_symbol = row["contractSymbol"]
        scraped = scrape_option_history_table(contract_symbol)
        if scraped.get("error") or scraped["history_df"].empty:
            results.append({
                "contract_symbol": contract_symbol, "side": row["side"], "strike": row["strike"],
                "expiration_date": row["expiration_date"], "current_oi": row["openInterest"],
                "score": None, "classification": "No trading history found (possibly stale)",
            })
        else:
            score = score_contract_flow(scraped["history_df"], price_pctile, FLOW_PRICE_WINDOW)
            results.append({
                "contract_symbol": contract_symbol, "side": row["side"], "strike": row["strike"],
                "expiration_date": row["expiration_date"], "current_oi": row["openInterest"],
                "score": score, "classification": classify_flow(row["side"], score),
            })
        time.sleep(FLOW_FETCH_DELAY_SECONDS)

    results_df = pd.DataFrame(results)

    summary = {}
    for side in ["call", "put"]:
        sub = results_df[(results_df["side"] == side) & results_df["score"].notna()]
        if sub.empty:
            summary[side] = {"weighted_score": None, "verdict": "Insufficient data", "n": 0}
            continue
        weighted_score = float((sub["score"] * sub["current_oi"]).sum() / sub["current_oi"].sum())
        summary[side] = {
            "weighted_score": weighted_score,
            "verdict": classify_flow(side, weighted_score),
            "n": len(sub),
        }

    return {
        "symbol": symbol, "results_df": results_df, "summary": summary,
        "n_candidates": len(candidates), "error": None,
    }


def _flow_marker_symbol(side: str, classification: str) -> str:
    """Triangle direction encodes the ECONOMIC read, not the literal
    contract side. Confirmed bullish (BTO calls) and suspected put-writing
    (bullish-leaning, even though it's a put) both point up. Confirmed
    bearish (BTO puts) and suspected call-writing (bearish-leaning /
    distribution, even though it's a call) both point down. Mixed /
    no-history rows have no directional read, so they fall back to the
    literal side just to stay visually distinct."""
    if classification in ("Confirmed bullish (BTO-likely)", "Suspected put-writing"):
        return "triangle-up"
    if classification in ("Confirmed bearish (BTO-likely)", "Suspected call-writing"):
        return "triangle-down"
    return "triangle-up" if side == "call" else "triangle-down"


def add_btso_markers(fig, results_df: pd.DataFrame, labels: list):
    """Overlays BTO/STO triangle markers onto an ALREADY-BUILT figure --
    same idx/labels the base chart traces already use (see the
    pos_map pattern a few dozen lines below in the 'Top 3 Volume'
    annotation block, which this mirrors), so a call and a marker for the
    same expiry land in the same x-position automatically. Doesn't touch
    anything already on the figure -- just adds new traces on top.
    """
    import plotly.graph_objects as go

    if results_df is None or results_df.empty:
        return fig

    df = results_df.copy()
    df["expiration_date"] = pd.to_datetime(df["expiration_date"]).dt.strftime("%Y-%m-%d")
    pos_map = {lbl: i for i, lbl in enumerate(labels)}
    df["_x"] = df["expiration_date"].map(pos_map)
    df = df.dropna(subset=["_x"])  # a candidate's expiry not in the base chart's labels -- can't place it
    if df.empty:
        return fig

    max_oi = df["current_oi"].max() or 1
    for side in ["call", "put"]:
        sub = df[df["side"] == side]
        if sub.empty:
            continue
        colors = [FLOW_CLASS_COLORS.get(c, ThemeColors.FLOW_MIXED) for c in sub["classification"]]
        symbols = [_flow_marker_symbol(side, c) for c in sub["classification"]]
        sizes = 16 + 20 * (sub["current_oi"] / max_oi) ** 0.5
        fig.add_trace(go.Scatter(
            x=sub["_x"], y=sub["strike"],
            mode="markers",
            marker=dict(symbol=symbols, size=sizes, color=colors, line=dict(width=1.5, color=ThemeColors.FLOW_MARKER_OUTLINE)),
            name=f"{side.capitalize()} flow",
            customdata=np.stack([
                sub["contract_symbol"], sub["classification"],
                sub["current_oi"], sub["score"].fillna(-1),
            ], axis=-1),
            hovertemplate=(
                "%{customdata[0]}<br>"
                "Strike: $%{y}<br>"
                "OI: %{customdata[2]:,}<br>"
                "Score: %{customdata[3]:.2f}<br>"
                "%{customdata[1]}<extra></extra>"
            ),
        ))
    return fig


def make_live_option_chain_figure(
        symbol: str,
        show_unusual: bool = False,
        highlight_expiry: str | None = None,
        highlight_structure: str | None = None,
        view_mode: str = "oi",
        raw_chain: pd.DataFrame = None,
):
    """
    Create an option chain figure using live data from yfinance.

    Mirrors the look/feel of utils.make_option_chain_figure:
      - Plots top 3 OI strikes per expiry (1st/2nd/3rd) for calls & puts
      - Adds last-price line
      - Adds unified "Top 3 Volume" annotations across ALL expirations (with special highlight for #1)
      - Optional subtle vrect highlight for a specific expiry

    Pass raw_chain if you already have one (e.g. from a BTO/STO flow scan
    that needs the same data) to skip fetching it again.

    Returns:
        (figure, error_message, data_source) where data_source is "live" or None if error.
    """
    from option_project_x.scripts.utils import (
        get_last_price_and_change,
        get_full_name,
        build_option_chain_layout,
        finalize_fig
    )
    from option_project_x.themes.app_theme import marker_sizes, top_premium_marker_colors
    import plotly.graph_objects as go
    from html import escape

    symbol = (symbol or "").strip().upper()

    # ONE live fetch for this whole render (unless the caller already has
    # one) -- shared by the base-chart summary below and the top-3-volume
    # annotations further down (see fetch_raw_live_chain docstring).
    if raw_chain is None:
        raw_chain = fetch_raw_live_chain(symbol)

    # Get live data
    df, error = get_live_option_data(symbol, raw_df=raw_chain)
    if error:
        return None, error, None

    # Robust last/prev and daily change
    last_price, prev_close, chg_abs, chg_pct = get_last_price_and_change(symbol)

    # Prepare data for visualization
    labels = df['expiration_date'].dt.strftime('%Y-%m-%d').tolist()
    idx = np.arange(len(df))

    # Find highlighted expiry index if provided
    highlight_idx = None
    if highlight_expiry:
        try:
            highlight_idx = labels.index(highlight_expiry)
        except ValueError:
            pass

    # Replace zeros with None for cleaner line plots
    for col in (
        'call_strike_OI', 'put_strike_OI',
        'call_strike_OI_2nd',
        'put_strike_OI_2nd'
    ):
        if col in df.columns:
            df[col] = replace_zeros_with_none(df[col])

    view_mode = (view_mode or "oi").strip().lower()
    if view_mode not in ("oi", "premium"):
        view_mode = "oi"

    # Choose the sizing series
    if view_mode == "premium":
        call_data_1st = df["call_premium_OI"].fillna(0)
        call_data_2nd = df["call_premium_OI_2nd"].fillna(0)

        put_data_1st = df["put_premium_OI"].fillna(0)
        put_data_2nd = df["put_premium_OI_2nd"].fillna(0)
    else:
        call_data_1st = df["call_OI_OI"].fillna(0)
        call_data_2nd = df["call_OI_OI_2nd"].fillna(0)

        put_data_1st = df["put_OI_OI"].fillna(0)
        put_data_2nd = df["put_OI_OI_2nd"].fillna(0)

    # CHANGED — the local `_pair_sizes()` helper that used to sit here was
    # called twice (primary, then secondary) with separate peaks, so the two
    # series were normalized on independent scales and their marker sizes were
    # not comparable. Replaced by one shared normalization across all four
    # series. Kept identical to utils.make_option_chain_figure() so the cached
    # and live charts size markers the same way. See app_theme.marker_sizes().
    call_sizes, put_sizes, call_sizes_2nd, put_sizes_2nd = marker_sizes(
        call_data_1st, put_data_1st,
        call_data_2nd, put_data_2nd,
    )

    # Largest-$-premium call (gold) and put (purple), across both ranks.
    # Everything else keeps the normal translucent fill + call/put border.
    call_fill, call_line, call_fill_2nd, call_line_2nd = top_premium_marker_colors(
        df['call_premium_OI'], df['call_premium_OI_2nd'],
        df['call_strike_OI'], df['call_strike_OI_2nd'],
        fill=ThemeColors.CALL_MARKER_TRANSPARENT, line=ThemeColors.LINE_CALL_COLOR,
        top_fill=ThemeColors.TOP_CALL_PREMIUM_FILL, top_line=ThemeColors.TOP_CALL_PREMIUM_COLOR,
    )
    put_fill, put_line, put_fill_2nd, put_line_2nd = top_premium_marker_colors(
        df['put_premium_OI'], df['put_premium_OI_2nd'],
        df['put_strike_OI'], df['put_strike_OI_2nd'],
        fill=ThemeColors.PUT_MARKER_TRANSPARENT, line=ThemeColors.LINE_PUT_COLOR,
        top_fill=ThemeColors.TOP_PUT_PREMIUM_FILL, top_line=ThemeColors.TOP_PUT_PREMIUM_COLOR,
    )

    # Build traces with PRIMARY markers
    fig = go.Figure([
        go.Scatter(
            x=idx, y=df['call_strike_OI'], mode='markers+lines', name='Call Strike',
            line=dict(color=ThemeColors.LINE_CALL_COLOR, width=1.7),
            marker=dict(
                size=call_sizes,
                symbol=ThemeColors.MARKER_CALL_SYMBOL,
                sizemode='area',
                color=call_fill,
                line=dict(width=2.2, color=call_line)
            ),
            customdata=df[['call_volume_OI', 'call_OI_OI', 'call_contractSymbol_OI']].to_numpy(),
            hovertemplate=(
                    'CALL $%{y:.2f}<br>'
                    'Vol: %{customdata[0]}<br>'
                    'OI: %{customdata[1]}<br>'
                    'Premium: ' + df['call_premium_OI'].apply(lambda x: format_money_compact(float(x))) +
                    '<extra></extra>'
            ),
            connectgaps=True
        ),
        go.Scatter(
            x=idx, y=df['put_strike_OI'], mode='markers+lines', name='Put Strike',
            line=dict(color=ThemeColors.LINE_PUT_COLOR, width=1.7),
            marker=dict(
                size=put_sizes,
                symbol=ThemeColors.MARKER_PUT_SYMBOL,
                sizemode='area',
                color=put_fill,
                line=dict(width=2.2, color=put_line)
            ),
            customdata=df[['put_volume_OI', 'put_OI_OI', 'put_contractSymbol_OI']].to_numpy(),
            hovertemplate=(
                    'PUT $%{y:.2f}<br>'
                    'Vol: %{customdata[0]}<br>'
                    'OI: %{customdata[1]}<br>'
                    'Premium: ' + df['put_premium_OI'].apply(lambda x: format_money_compact(float(x))) +
                    '<extra></extra>'
            ),
            connectgaps=True
        ),
        go.Bar(
            x=idx, y=df['call_OI_sum'], name='Call OI Sum', yaxis='y2', opacity=0.45,
            marker_color=ThemeColors.BAR_CALL_COLOR, hovertemplate='%{y}<extra></extra>'
        ),
        go.Bar(
            x=idx, y=df['put_OI_sum'], name='Put OI Sum', yaxis='y2', opacity=0.45,
            marker_color=ThemeColors.BAR_PUT_COLOR, hovertemplate='%{y}<extra></extra>'
        )
    ])

    # Add 2nd largest OI with smaller markers + lines
    fig.add_trace(
        go.Scatter(
            x=idx, y=df['call_strike_OI_2nd'],
            mode='markers+lines',
            name='Call Strike (2nd)',
            line=dict(color=ThemeColors.LINE_CALL_COLOR, width=1.2, dash='dot'),
            marker=dict(
                size=call_sizes_2nd,
                symbol=ThemeColors.MARKER_CALL_SYMBOL,
                sizemode='area',
                color=call_fill_2nd,
                line=dict(width=1.5, color=call_line_2nd)
            ),
            opacity=0.5,
            customdata=df[['call_OI_OI_2nd', 'call_contractSymbol_OI_2nd']].to_numpy(),
            hovertemplate=(
                '2nd CALL $%{y:.2f}<br>'
                'OI: %{customdata[0]}<br>'
                'Premium: ' + df['call_premium_OI_2nd'].apply(
                    lambda x: format_money_compact(float(x))
                ) +
                '<extra></extra>'
            ),
            connectgaps=True
        )
    )
    fig.add_trace(
        go.Scatter(
            x=idx, y=df['put_strike_OI_2nd'],
            mode='markers+lines',
            name='Put Strike (2nd)',
            line=dict(color=ThemeColors.LINE_PUT_COLOR, width=1.2, dash='dot'),
            marker=dict(
                size=put_sizes_2nd,
                symbol=ThemeColors.MARKER_PUT_SYMBOL,
                sizemode='area',
                color=put_fill_2nd,
                line=dict(width=1.5, color=put_line_2nd)
            ),
            opacity=0.5,
            customdata=df[['put_OI_OI_2nd', 'put_contractSymbol_OI_2nd']].to_numpy(),
            hovertemplate=(
                '2nd PUT $%{y:.2f}<br>'
                'OI: %{customdata[0]}<br>'
                'Premium: ' + df['put_premium_OI_2nd'].apply(
                    lambda x: format_money_compact(float(x))
                ) +
                '<extra></extra>'
            ),
            connectgaps=True
        )
    )
    # Highlight expiration date band (optional)
    if highlight_idx is not None:
        structure = (highlight_structure or "").strip().upper()
        shade = {
            "BULLISH": ThemeColors.STRUCTURE_BULL_SHADE,
            "BEARISH": ThemeColors.STRUCTURE_BEAR_SHADE,
        }.get(structure, ThemeColors.STRUCTURE_NEUTRAL_SHADE)

        fig.add_vrect(
            x0=highlight_idx - 0.5,
            x1=highlight_idx + 0.5,
            fillcolor=shade,
            layer="below",
            line_width=0
        )

    # Last price line
    if last_price is not None:
        fig.add_hline(
            y=last_price,
            line=dict(color=ThemeColors.CURRENT_PRICE_LINE_COLOR, dash='dash'),
            annotation_text=f"Last Price: ${last_price:.2f}",
            annotation_position='top right',
            annotation_font_color=ThemeColors.TEXT_PRIMARY
        )

    # Unified annotation system: Top 3 volume contracts (live)
    summary = get_live_chain_summary(symbol, raw_df=raw_chain)
    top_contracts = summary.get('top_volume_contracts', [])

    if top_contracts:
        pos_map = {lbl: i for i, lbl in enumerate(labels)}

        for rank, contract in enumerate(top_contracts[:3], start=1):
            exp_key = contract['expiration']
            key = pd.to_datetime(exp_key).strftime('%Y-%m-%d')
            if key not in pos_map:
                continue

            pos = pos_map[key]
            strike = float(contract['strike'])
            side = (contract['side'] or '').upper()
            volume = int(contract['volume'])
            spent = float(contract.get('spent', 0))

            is_call = side == 'CALL'
            vol_fmt = format_volume_compact(volume)
            spent_fmt = format_money_compact(spent)

            annotation_text = (
                f"${strike:.0f} {side}<br>"
                f"Vol: {vol_fmt}<br>"
                f"{spent_fmt}"
            )

            ay = -45 if is_call else 45
            border_color = ThemeColors.LINE_CALL_COLOR if is_call else ThemeColors.LINE_PUT_COLOR

            # Special light blue background for #1 ranked contract
            if rank == 1:
                bg_color = ThemeColors.CALLOUT_TOP_BG
                border_width = 3.0
                font_size = Fonts.CALLOUT_TOP
            else:
                bg_color = ThemeColors.ANNOTATION_BG
                border_width = 2.5
                font_size = Fonts.CALLOUT

            fig.add_annotation(
                x=pos,
                y=strike,
                text=annotation_text,
                showarrow=True,
                arrowhead=2,
                arrowsize=1,
                arrowwidth=2,
                ax=0,
                ay=ay,
                bgcolor=bg_color,
                bordercolor=border_color,
                borderwidth=border_width,
                borderpad=6,
                font=dict(
                    size=font_size,
                    color=ThemeColors.TEXT_ON_DARK,
                    family=Fonts.ANNOTATION
                ),
                align="center",
                opacity=0.95
            )

            marker_size = 24 if rank == 1 else 20
            marker_opacity = 1.0 if rank == 1 else 0.85

            fig.add_trace(
                go.Scatter(
                    x=[pos],
                    y=[strike],
                    mode='markers',
                    showlegend=False,
                    marker=dict(
                        size=marker_size,
                        symbol='circle',
                        color=ThemeColors.POSITIVE_COLOR if is_call else ThemeColors.NEGATIVE_COLOR,
                        line=dict(width=3, color=ThemeColors.TEXT_ON_DARK),
                        opacity=marker_opacity
                    ),
                    hovertemplate=(
                        f"<b>TOP #{rank} VOLUME</b><br>"
                        f"Strike: ${strike:.2f}<br>"
                        f"Vol: {vol_fmt}<br>"
                        f"Spent: {spent_fmt}<extra></extra>"
                    )
                )
            )

    # Layout
    full_name = get_full_name(symbol)
    fig.update_layout(**build_option_chain_layout(
        symbol=symbol,
        full_name=full_name,
        last_price=last_price,
        idx=list(idx),
        labels=labels
    ))

    # Build title with LIVE indicator
    safe_name = escape(full_name)
    TICKER_SIZE_PX = Fonts.CHART_TICKER
    NAME_SIZE_PX = Fonts.CHART_NAME

    ticker_html = f"<span style='font-weight:800; font-size:{TICKER_SIZE_PX}px'>{symbol}</span>"
    name_html = f"<span style='font-style:italic; font-size:{NAME_SIZE_PX}px'>{safe_name}</span>"
    live_badge = (f"<span style='background-color:{ThemeColors.LIVE_ACCENT}; padding:2px 6px; border-radius:3px; "
                  f"font-size:{Fonts.LIVE_BADGE}px; font-weight:bold;'>LIVE</span>")

    price_html = ""
    if last_price is not None:
        price_html = f"${last_price:,.2f}"
        if chg_pct is not None:
            pct_color = ThemeColors.POSITIVE_COLOR if chg_pct > 0 else (
                ThemeColors.NEGATIVE_COLOR if chg_pct < 0 else ThemeColors.TEXT_PRIMARY
            )
            pct_html = f"<span style='color:{pct_color}'>{chg_pct:+.2f}%</span>"
            price_html = f"{price_html} ({pct_html})"

    title_parts = [f"{ticker_html} | {name_html}", live_badge]
    if price_html:
        title_parts.append(price_html)

    if highlight_expiry:
        title_parts.append(f"Expiry: {highlight_expiry}")

    title_html = " | ".join(title_parts)

    current_title = (fig.layout.title.to_plotly_json() if fig.layout.title else {})
    fig.update_layout(title={**current_title, "text": title_html})

    finalize_fig(fig)
    return fig, None, "live"