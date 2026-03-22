"""
Delta page — snapshot-to-snapshot change detection.

Compares the two most recent options_YYYYMMDD_HHMMSS.db files found in the
working directory and surfaces the largest changes across three tables:

  option_chain            → OI shifts, volume spikes, IV moves, strike rotations
  unusual_volume_report   → entries, exits, label escalations / de-escalations
  market_structure_report → structure flips, score changes, new/dropped tickers

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
NOTE on cleanup_old_db_archives (query_options.py)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
The current implementation deletes ALL older DBs after each run completes.
For this page to always have two files to compare, change the slice in
cleanup_old_db_archives from db_files[1:] → db_files[2:]:

    for db_file in db_files[2:]:   # keep current + 1 prior
        db_file.unlink()
"""

import logging
import re
import sqlite3
from pathlib import Path

import dash
import pandas as pd
from dash import dcc, html, dash_table, Input, Output
from dash.dash_table.Format import Format, Group, Scheme, Symbol

from option_project_x.themes.app_theme import (
    TABLE_STYLE_CELL,
    TABLE_STYLE_HEADER,
    TABLE_STYLE_TABLE,
    ThemeColors,
)

logger = logging.getLogger(__name__)
dash.register_page(__name__, path="/delta", name="Delta")

DB_DIR  = Path(".")
DB_GLOB = "options_*.db"
_TS_RE  = re.compile(r"options_(\d{8}_\d{6})\.db")

MONEY_FMT = Format(
    symbol=Symbol.yes, symbol_prefix="$",
    group=Group.yes, group_delimiter=",",
    scheme=Scheme.fixed, precision=0
)
PCT_FMT = Format(scheme=Scheme.fixed, precision=2)
INT_FMT = Format(group=Group.yes, group_delimiter=",", scheme=Scheme.fixed, precision=0)

# ── DB helpers ─────────────────────────────────────────────────────────────────

def _find_db_pair():
    """Return (prior_path, current_path) sorted by embedded timestamp, or None."""
    files = sorted(
        [p for p in DB_DIR.glob(DB_GLOB) if _TS_RE.match(p.name)],
        key=lambda p: _TS_RE.match(p.name).group(1),
    )
    return (files[-2], files[-1]) if len(files) >= 2 else None


def _ts_label(p: Path) -> str:
    m = _TS_RE.match(p.name)
    if not m:
        return p.name
    r = m.group(1)
    return f"{r[:4]}-{r[4:6]}-{r[6:8]} {r[9:11]}:{r[11:13]}:{r[13:15]}"


def _read(db: Path, table: str, cols: str = "*") -> pd.DataFrame:
    with sqlite3.connect(str(db)) as c:
        return pd.read_sql(f"SELECT {cols} FROM {table}", c)


# ── Signal classification ──────────────────────────────────────────────────────

_UV_RANK = {
    "unranked": 0, "4-5x": 1, "5-7x": 2, "7-10x": 3,
    "10-20x": 4, "20-40x": 5, "40-60x": 6, "60x": 7,
}


def classify_signal(vol_delta: float, oi_delta: float, iv_delta: float,
                    strike_changed: bool) -> str:
    if strike_changed:
        return "Strike Rotation — New Dominant Contract"
    vol_up = vol_delta >  0
    oi_up  = oi_delta  >  0
    iv_up  = iv_delta  >  0.001
    iv_dn  = iv_delta  < -0.001
    if vol_up and oi_up and iv_up:   return "Aggressive Opening (Likely Buying)"
    if vol_up and oi_up and iv_dn:   return "Opening (Likely Vol Selling)"
    if vol_up and oi_up:             return "Opening (IV Neutral)"
    if vol_up and not oi_up and iv_up: return "Closing — Short Covering / Exit"
    if vol_up and not oi_up and iv_dn: return "Closing / Low Conviction"
    if vol_up and not oi_up:         return "Volume Spike (OI Stable)"
    if not vol_up and oi_up and iv_up: return "Silent Accumulation + IV Expansion"
    if not vol_up and oi_up and iv_dn: return "Silent Accumulation (Vol Selling)"
    if not vol_up and oi_up:         return "Silent Accumulation"
    if not vol_up and not oi_up and iv_up:  return "IV Expansion (No New Activity)"
    if not vol_up and not oi_up and iv_dn:  return "IV Compression / Quiet"
    return "No Significant Change"


# ── Slot definitions ───────────────────────────────────────────────────────────
# Each tuple: (rank_label, side, strike_col, volume_col, oi_col, iv_col, premium_col)

OI_SLOTS = [
    ("#1", "CALL", "call_strike_OI",     "call_volume_OI",     "call_OI_OI",     "call_iv_OI",     "call_premium_OI"),
    ("#2", "CALL", "call_strike_OI_2nd", "call_volume_OI_2nd", "call_OI_OI_2nd", "call_iv_OI_2nd", "call_premium_OI_2nd"),
    ("#3", "CALL", "call_strike_OI_3rd", "call_volume_OI_3rd", "call_OI_OI_3rd", "call_iv_OI_3rd", "call_premium_OI_3rd"),
    ("#1", "PUT",  "put_strike_OI",      "put_volume_OI",      "put_OI_OI",      "put_iv_OI",      "put_premium_OI"),
    ("#2", "PUT",  "put_strike_OI_2nd",  "put_volume_OI_2nd",  "put_OI_OI_2nd",  "put_iv_OI_2nd",  "put_premium_OI_2nd"),
    ("#3", "PUT",  "put_strike_OI_3rd",  "put_volume_OI_3rd",  "put_OI_OI_3rd",  "put_iv_OI_3rd",  "put_premium_OI_3rd"),
]
VOL_SLOTS = [
    ("#1", "CALL", "call_strike_vol", "call_volume_vol", "call_OI_vol", "call_iv_vol", None),
    ("#1", "PUT",  "put_strike_vol",  "put_volume_vol",  "put_OI_vol",  "put_iv_vol",  None),
]

_ALL_NUMERIC = list({
    c for slot in OI_SLOTS + VOL_SLOTS for c in slot[2:] if c
})


# ── Core diff engine ───────────────────────────────────────────────────────────

def load_delta() -> dict:
    """
    Compute all diffs between the two most recent DB snapshots.
    Returns a dict with keys: meta, oi_changes, vol_changes, iv_changes,
    rotations, unusual, ms_changes.
    """
    pair = _find_db_pair()
    if pair is None:
        return {"error": "Need at least two options_*.db files in the working directory."}

    prior_path, curr_path = pair
    meta = {
        "prior_ts":   _ts_label(prior_path),
        "curr_ts":    _ts_label(curr_path),
        "prior_file": prior_path.name,
        "curr_file":  curr_path.name,
    }

    # ── option_chain ──────────────────────────────────────────────────────
    oc_cols = "ticker, expiration_date, sector, industry, spot_price, " + ", ".join(_ALL_NUMERIC)
    old_oc  = _read(prior_path, "option_chain", oc_cols).set_index(["ticker", "expiration_date"])
    new_oc  = _read(curr_path,  "option_chain", oc_cols).set_index(["ticker", "expiration_date"])

    num_cols = [c for c in _ALL_NUMERIC if c in old_oc.columns and c in new_oc.columns]
    old_num  = old_oc[num_cols].apply(pd.to_numeric, errors="coerce").fillna(0)
    new_num  = new_oc[num_cols].apply(pd.to_numeric, errors="coerce").fillna(0)

    common_idx = old_num.index.intersection(new_num.index)

    def _v(df, idx, col):
        try:
            return float(df.loc[idx, col]) if col and col in df.columns else 0.0
        except (KeyError, TypeError):
            return 0.0

    oi_rows, vol_rows, iv_rows, rotation_rows = [], [], [], []

    for idx in common_idx:
        ticker, expiry = idx
        sector   = str(old_oc.loc[idx, "sector"])   if idx in old_oc.index else ""
        industry = str(old_oc.loc[idx, "industry"]) if idx in old_oc.index else ""
        spot     = _v(old_oc, idx, "spot_price")

        for slot_label, side, sc, vc, oc_col, ivc, prem_c in (OI_SLOTS + VOL_SLOTS):
            s_old = _v(old_num, idx, sc);   s_new = _v(new_num, idx, sc)
            v_old = _v(old_num, idx, vc);   v_new = _v(new_num, idx, vc)
            o_old = _v(old_num, idx, oc_col); o_new = _v(new_num, idx, oc_col)
            i_old = _v(old_num, idx, ivc);  i_new = _v(new_num, idx, ivc)
            p_old = _v(old_num, idx, prem_c); p_new = _v(new_num, idx, prem_c)

            v_d = v_new - v_old
            o_d = o_new - o_old
            i_d = i_new - i_old
            p_d = p_new - p_old
            rotated = (s_old != 0) and (s_new != 0) and (s_old != s_new)

            # Skip entirely unchanged slots
            if v_d == 0 and o_d == 0 and abs(i_d) < 1e-6 and not rotated:
                continue

            signal = classify_signal(v_d, o_d, i_d, rotated)

            # Normalised % change — puts every ticker on the same scale regardless
            # of raw size. A brand-new contract (prior = 0) gets 999 so it always
            # surfaces as a high-priority event.
            oi_pct  = round((o_d / o_old * 100) if o_old > 0 else (999.0 if o_d > 0 else 0.0), 1)
            vol_pct = round((v_d / v_old * 100) if v_old > 0 else (999.0 if v_d > 0 else 0.0), 1)

            row = {
                "ticker": ticker, "expiry": expiry,
                "sector": sector, "industry": industry,
                "side": side, "rank": slot_label,
                "spot": round(spot, 2),
                "strike_old": s_old, "strike_new": s_new,
                "vol_old":  int(v_old), "vol_new":  int(v_new), "vol_delta": int(v_d),
                "oi_old":   int(o_old), "oi_new":   int(o_new), "oi_delta":  int(o_d),
                "iv_old":   round(i_old * 100, 2), "iv_new": round(i_new * 100, 2),
                "iv_delta": round(i_d * 100, 2),
                "prem_old": int(p_old), "prem_new": int(p_new), "prem_delta": int(p_d),
                "signal": signal,
                "oi_pct":      oi_pct,
                "vol_pct":     vol_pct,
                "abs_oi":      abs(o_d),
                "abs_vol":     abs(v_d),
                "abs_iv":      abs(i_d),
                "abs_oi_pct":  abs(oi_pct),
                "abs_vol_pct": abs(vol_pct),
            }

            if rotated:
                rotation_rows.append(row)
            else:
                is_vol_slot = prem_c is None
                if abs(o_d) > 0 and not is_vol_slot:
                    oi_rows.append(row)
                if abs(v_d) > 0:
                    vol_rows.append(row)
                if abs(i_d) > 1e-4:
                    iv_rows.append(row)

    def _df(rows, sort_col):
        if not rows:
            return pd.DataFrame()
        return pd.DataFrame(rows).sort_values(sort_col, ascending=False).reset_index(drop=True)

    # ── unusual_volume_report ──────────────────────────────────────────────
    old_uv = _read(prior_path, "unusual_volume_report")
    new_uv = _read(curr_path,  "unusual_volume_report")

    def _uv_key(df):
        return df["ticker"] + "|" + df["expiration_date"] + "|" + df["side"]

    old_uv["_k"] = _uv_key(old_uv)
    new_uv["_k"] = _uv_key(new_uv)
    old_k, new_k = set(old_uv["_k"]), set(new_uv["_k"])
    uv_rows = []

    for _, r in new_uv[new_uv["_k"].isin(new_k - old_k)].iterrows():
        uv_rows.append({"ticker": r.ticker, "expiry": r.expiration_date,
                        "side": r.side.upper(), "sector": r.sector, "industry": r.industry,
                        "strike": r.strike, "event": "🆕 ENTERED",
                        "label_old": "—", "label_new": r.unusualness,
                        "volume": int(r.volume), "oi": int(r.openInterest),
                        "total_spent": int(r.total_spent)})

    for _, r in old_uv[old_uv["_k"].isin(old_k - new_k)].iterrows():
        uv_rows.append({"ticker": r.ticker, "expiry": r.expiration_date,
                        "side": r.side.upper(), "sector": r.sector, "industry": r.industry,
                        "strike": r.strike, "event": "❌ DROPPED",
                        "label_old": r.unusualness, "label_new": "—",
                        "volume": int(r.volume), "oi": int(r.openInterest),
                        "total_spent": int(r.total_spent)})

    old_uv_i = old_uv[old_uv["_k"].isin(old_k & new_k)].set_index("_k")
    new_uv_i = new_uv[new_uv["_k"].isin(old_k & new_k)].set_index("_k")
    for key in (old_k & new_k):
        l_old = old_uv_i.loc[key, "unusualness"]
        l_new = new_uv_i.loc[key, "unusualness"]
        if l_old == l_new:
            continue
        o_r, n_r = _UV_RANK.get(l_old, 0), _UV_RANK.get(l_new, 0)
        event = "⬆ ESCALATED" if n_r > o_r else ("⬇ DE-ESCALATED" if n_r < o_r else "↔ CHANGED")
        r = new_uv_i.loc[key]
        uv_rows.append({"ticker": r.ticker, "expiry": r.expiration_date,
                        "side": r.side.upper(), "sector": r.sector, "industry": r.industry,
                        "strike": r.strike, "event": event,
                        "label_old": l_old, "label_new": l_new,
                        "volume": int(r.volume), "oi": int(r.openInterest),
                        "total_spent": int(r.total_spent)})

    # ── market_structure_report ────────────────────────────────────────────
    old_ms = _read(prior_path, "market_structure_report")
    new_ms = _read(curr_path,  "market_structure_report")

    def _ms_key(df):
        return df["ticker"] + "|" + df["expiration_date"]

    old_ms["_k"] = _ms_key(old_ms)
    new_ms["_k"] = _ms_key(new_ms)
    old_mk, new_mk = set(old_ms["_k"]), set(new_ms["_k"])
    ms_rows = []

    for _, r in new_ms[new_ms["_k"].isin(new_mk - old_mk)].iterrows():
        ms_rows.append({"ticker": r.ticker, "expiry": r.expiration_date,
                        "sector": r.sector, "industry": r.industry,
                        "event": "🆕 ENTERED TOP PLAYS",
                        "structure_old": "—", "structure_new": r.structure,
                        "score_old": 0.0, "score_new": round(float(r.final_score), 2),
                        "score_delta": round(float(r.final_score), 2),
                        "pct_diff": round(float(r.pct_diff), 1),
                        "days_to_expiry": int(r.days_to_expiry)})

    for _, r in old_ms[old_ms["_k"].isin(old_mk - new_mk)].iterrows():
        ms_rows.append({"ticker": r.ticker, "expiry": r.expiration_date,
                        "sector": r.sector, "industry": r.industry,
                        "event": "❌ DROPPED FROM TOP PLAYS",
                        "structure_old": r.structure, "structure_new": "—",
                        "score_old": round(float(r.final_score), 2), "score_new": 0.0,
                        "score_delta": round(-float(r.final_score), 2),
                        "pct_diff": round(float(r.pct_diff), 1),
                        "days_to_expiry": int(r.days_to_expiry)})

    old_ms_i = old_ms[old_ms["_k"].isin(old_mk & new_mk)].set_index("_k")
    new_ms_i = new_ms[new_ms["_k"].isin(old_mk & new_mk)].set_index("_k")
    for key in (old_mk & new_mk):
        o, n = old_ms_i.loc[key], new_ms_i.loc[key]
        s_old, s_new = str(o.structure), str(n.structure)
        sc_old, sc_new = float(o.final_score), float(n.final_score)
        sc_d = sc_new - sc_old
        if s_old != s_new:
            event = f"🔄 FLIP: {s_old} → {s_new}"
        elif abs(sc_d) > 0.01:
            event = "📈 SCORE ↑" if sc_d > 0 else "📉 SCORE ↓"
        else:
            continue
        ms_rows.append({"ticker": n.ticker, "expiry": n.expiration_date,
                        "sector": n.sector, "industry": n.industry,
                        "event": event,
                        "structure_old": s_old, "structure_new": s_new,
                        "score_old": round(sc_old, 2), "score_new": round(sc_new, 2),
                        "score_delta": round(sc_d, 2),
                        "pct_diff": round(float(n.pct_diff), 1),
                        "days_to_expiry": int(n.days_to_expiry)})

    ms_df = (pd.DataFrame(ms_rows).sort_values("score_delta", key=abs, ascending=False)
             if ms_rows else pd.DataFrame())

    return {
        "meta":        meta,
        "oi_changes":  _df(oi_rows,       "abs_oi_pct"),
        "vol_changes": _df(vol_rows,      "abs_vol_pct"),
        "iv_changes":  _df(iv_rows,       "abs_iv"),
        "rotations":   _df(rotation_rows, "oi_new"),
        "unusual":     pd.DataFrame(uv_rows) if uv_rows else pd.DataFrame(),
        "ms_changes":  ms_df,
    }


# ── Table column schemas ───────────────────────────────────────────────────────

def _oc_cols():
    return [
        {"name": "Ticker",    "id": "ticker"},
        {"name": "Expiry",    "id": "expiry"},
        {"name": "Side",      "id": "side"},
        {"name": "Rank",      "id": "rank"},
        {"name": "Spot",      "id": "spot",        "type": "numeric", "format": PCT_FMT},
        {"name": "Strike",    "id": "strike_new",  "type": "numeric", "format": PCT_FMT},
        {"name": "OI (prev)", "id": "oi_old",      "type": "numeric", "format": INT_FMT},
        {"name": "OI (now)",  "id": "oi_new",      "type": "numeric", "format": INT_FMT},
        {"name": "Δ OI",      "id": "oi_delta",    "type": "numeric", "format": INT_FMT},
        {"name": "Δ OI%",     "id": "oi_pct",      "type": "numeric", "format": PCT_FMT},
        {"name": "Vol (prev)","id": "vol_old",     "type": "numeric", "format": INT_FMT},
        {"name": "Vol (now)", "id": "vol_new",     "type": "numeric", "format": INT_FMT},
        {"name": "Δ Vol",     "id": "vol_delta",   "type": "numeric", "format": INT_FMT},
        {"name": "Δ Vol%",    "id": "vol_pct",     "type": "numeric", "format": PCT_FMT},
        {"name": "IV prev%",  "id": "iv_old",      "type": "numeric", "format": PCT_FMT},
        {"name": "IV now%",   "id": "iv_new",      "type": "numeric", "format": PCT_FMT},
        {"name": "Δ IV%",     "id": "iv_delta",    "type": "numeric", "format": PCT_FMT},
        {"name": "Prem (prev)","id":"prem_old",    "type": "numeric", "format": MONEY_FMT},
        {"name": "Prem (now)","id": "prem_new",    "type": "numeric", "format": MONEY_FMT},
        {"name": "Δ Prem",    "id": "prem_delta",  "type": "numeric", "format": MONEY_FMT},
        {"name": "Signal",    "id": "signal"},
    ]


def _rot_cols():
    return [
        {"name": "Ticker",     "id": "ticker"},
        {"name": "Expiry",     "id": "expiry"},
        {"name": "Side",       "id": "side"},
        {"name": "Rank",       "id": "rank"},
        {"name": "Spot",       "id": "spot",       "type": "numeric", "format": PCT_FMT},
        {"name": "Old Strike", "id": "strike_old", "type": "numeric", "format": PCT_FMT},
        {"name": "New Strike", "id": "strike_new", "type": "numeric", "format": PCT_FMT},
        {"name": "OI (prev)",  "id": "oi_old",     "type": "numeric", "format": INT_FMT},
        {"name": "OI (now)",   "id": "oi_new",     "type": "numeric", "format": INT_FMT},
        {"name": "Δ Prem",     "id": "prem_delta", "type": "numeric", "format": MONEY_FMT},
        {"name": "Signal",     "id": "signal"},
    ]


def _uv_cols():
    return [
        {"name": "Ticker",     "id": "ticker"},
        {"name": "Expiry",     "id": "expiry"},
        {"name": "Side",       "id": "side"},
        {"name": "Strike",     "id": "strike",      "type": "numeric", "format": PCT_FMT},
        {"name": "Event",      "id": "event"},
        {"name": "Was",        "id": "label_old"},
        {"name": "Now",        "id": "label_new"},
        {"name": "Volume",     "id": "volume",      "type": "numeric", "format": INT_FMT},
        {"name": "OI",         "id": "oi",          "type": "numeric", "format": INT_FMT},
        {"name": "Total Spent","id": "total_spent", "type": "numeric", "format": MONEY_FMT},
    ]


def _ms_cols():
    return [
        {"name": "Ticker",      "id": "ticker"},
        {"name": "Expiry",      "id": "expiry"},
        {"name": "Event",       "id": "event"},
        {"name": "Was",         "id": "structure_old"},
        {"name": "Now",         "id": "structure_new"},
        {"name": "Score (prev)","id": "score_old",   "type": "numeric", "format": PCT_FMT},
        {"name": "Score (now)", "id": "score_new",   "type": "numeric", "format": PCT_FMT},
        {"name": "Δ Score",     "id": "score_delta", "type": "numeric", "format": PCT_FMT},
        {"name": "% Diff",      "id": "pct_diff",    "type": "numeric", "format": PCT_FMT},
        {"name": "DTE",         "id": "days_to_expiry", "type": "numeric"},
    ]


# ── Shared styles ──────────────────────────────────────────────────────────────

_CELL = {
    **TABLE_STYLE_CELL,
    "fontSize": "11px", "padding": "4px 6px",
    "textAlign": "center", "height": "28px",
    "lineHeight": "1.2", "color": "#ffffff",
    "backgroundColor": "transparent",
}
_HEADER = {
    **TABLE_STYLE_HEADER,
    "fontSize": "10px", "padding": "4px 6px",
    "height": "25px", "fontWeight": "bold", "color": "#ffffff",
}
_COND = [
    {"if": {"state": "active"},   "border": "1px solid #8A2BE2", "outline": "none", "backgroundColor": "transparent"},
    {"if": {"state": "selected"}, "border": "1px solid #8A2BE2", "outline": "none", "backgroundColor": "transparent"},
    # Delta colouring
    {"if": {"filter_query": "{oi_delta} > 0",    "column_id": "oi_delta"},   "color": "#32a852", "fontWeight": "bold"},
    {"if": {"filter_query": "{oi_delta} < 0",    "column_id": "oi_delta"},   "color": "#de3557", "fontWeight": "bold"},
    {"if": {"filter_query": "{oi_pct} > 0",      "column_id": "oi_pct"},     "color": "#32a852", "fontWeight": "bold"},
    {"if": {"filter_query": "{oi_pct} < 0",      "column_id": "oi_pct"},     "color": "#de3557", "fontWeight": "bold"},
    {"if": {"filter_query": "{vol_delta} > 0",   "column_id": "vol_delta"},  "color": "#32a852", "fontWeight": "bold"},
    {"if": {"filter_query": "{vol_delta} < 0",   "column_id": "vol_delta"},  "color": "#de3557", "fontWeight": "bold"},
    {"if": {"filter_query": "{vol_pct} > 0",     "column_id": "vol_pct"},    "color": "#32a852", "fontWeight": "bold"},
    {"if": {"filter_query": "{vol_pct} < 0",     "column_id": "vol_pct"},    "color": "#de3557", "fontWeight": "bold"},
    {"if": {"filter_query": "{iv_delta} > 0",    "column_id": "iv_delta"},   "color": "#FFD700", "fontWeight": "bold"},
    {"if": {"filter_query": "{iv_delta} < 0",    "column_id": "iv_delta"},   "color": "#aaaaff", "fontWeight": "bold"},
    {"if": {"filter_query": "{prem_delta} > 0",  "column_id": "prem_delta"}, "color": "#32a852", "fontWeight": "bold"},
    {"if": {"filter_query": "{prem_delta} < 0",  "column_id": "prem_delta"}, "color": "#de3557", "fontWeight": "bold"},
    {"if": {"filter_query": "{score_delta} > 0", "column_id": "score_delta"},"color": "#32a852", "fontWeight": "bold"},
    {"if": {"filter_query": "{score_delta} < 0", "column_id": "score_delta"},"color": "#de3557", "fontWeight": "bold"},
    # Side colouring
    {"if": {"filter_query": '{side} = "CALL"', "column_id": "side"}, "color": "#32a852", "fontWeight": "bold"},
    {"if": {"filter_query": '{side} = "PUT"',  "column_id": "side"}, "color": "#de3557", "fontWeight": "bold"},
]


def _table(tid, cols, rows, sort_col=None, hidden=None):
    sort_by = [{"column_id": sort_col, "direction": "desc"}] if sort_col else []
    return dash_table.DataTable(
        id=tid, columns=cols, data=rows,
        page_size=25, sort_action="native", sort_by=sort_by,
        hidden_columns=hidden or [],
        style_table={**TABLE_STYLE_TABLE, "fontSize": "11px"},
        style_cell=_CELL, style_header=_HEADER,
        style_data_conditional=_COND,
    )


# ── Summary badge ──────────────────────────────────────────────────────────────

def _badge(label, count, colour):
    return html.Span(f"{label}: {count}", style={
        "backgroundColor": colour, "color": "white",
        "borderRadius": "12px", "padding": "3px 10px",
        "fontSize": "11px", "fontWeight": "bold", "marginRight": "8px",
    })


# ── Layout ─────────────────────────────────────────────────────────────────────

layout = html.Div([
    html.Div(id="delta-header", style={
        "backgroundColor": "#1e2126", "borderRadius": "6px",
        "border": "1px solid #343a40", "padding": "10px 15px", "marginBottom": "10px",
    }),
    html.Div(id="delta-summary", style={"marginBottom": "12px"}),
    dcc.Tabs(
        id="delta-tabs", value="all",
        colors={"border": "#343a40", "primary": "#8A2BE2", "background": "#1e2126"},
        style={"fontSize": "12px"},
        children=[
            dcc.Tab(label="⚡ All Changes",    value="all",       style={"color": "#FFD700"}, selected_style={"color": "#FFD700", "backgroundColor": "#343a40", "fontWeight": "bold"}),
            dcc.Tab(label="OI Changes",       value="oi",        style={"color": "#aaa"}, selected_style={"color": "white", "backgroundColor": "#343a40"}),
            dcc.Tab(label="Volume Spikes",    value="vol",       style={"color": "#aaa"}, selected_style={"color": "white", "backgroundColor": "#343a40"}),
            dcc.Tab(label="IV Moves",         value="iv",        style={"color": "#aaa"}, selected_style={"color": "white", "backgroundColor": "#343a40"}),
            dcc.Tab(label="Strike Rotations", value="rotations", style={"color": "#aaa"}, selected_style={"color": "white", "backgroundColor": "#343a40"}),
            dcc.Tab(label="Unusual Activity", value="unusual",   style={"color": "#aaa"}, selected_style={"color": "white", "backgroundColor": "#343a40"}),
            dcc.Tab(label="Market Structure", value="ms",        style={"color": "#aaa"}, selected_style={"color": "white", "backgroundColor": "#343a40"}),
        ],
    ),
    html.Div(id="delta-tab-content", style={"marginTop": "10px"}),
    dcc.Store(id="delta-store"),
], style={"padding": "15px"})


# ── Callbacks ──────────────────────────────────────────────────────────────────

@dash.callback(
    Output("delta-store",   "data"),
    Output("delta-header",  "children"),
    Output("delta-summary", "children"),
    Input("delta-header",   "id"),
)
def populate_store(_):
    delta = load_delta()

    if "error" in delta:
        msg = html.P(delta["error"], style={"color": "#de3557", "fontWeight": "bold"})
        return {}, msg, ""

    m = delta["meta"]
    header = html.Div([
        html.Span("📸 Prior: ",   style={"color": "#aaa",   "fontSize": "12px"}),
        html.Span(f"{m['prior_ts']}  ({m['prior_file']})",
                  style={"color": "white", "fontWeight": "bold", "fontSize": "12px", "marginRight": "25px"}),
        html.Span("📸 Current: ", style={"color": "#aaa",   "fontSize": "12px"}),
        html.Span(f"{m['curr_ts']}  ({m['curr_file']})",
                  style={"color": "white", "fontWeight": "bold", "fontSize": "12px"}),
    ])

    def _n(k): return len(delta[k]) if isinstance(delta[k], pd.DataFrame) and not delta[k].empty else 0

    summary = html.Div([
        _badge("OI Changes",      _n("oi_changes"),  "#2c6e49"),
        _badge("Vol Spikes",      _n("vol_changes"), "#1d6996"),
        _badge("IV Moves",        _n("iv_changes"),  "#7b4f12"),
        _badge("Rotations",       _n("rotations"),   "#8A2BE2"),
        _badge("Unusual Δ",       _n("unusual"),     "#c94040"),
        _badge("Market Str Δ",    _n("ms_changes"),  "#2c5f8a"),
    ])

    store = {
        k: (v.to_dict("records") if isinstance(v, pd.DataFrame) else v)
        for k, v in delta.items() if k != "meta"
    }
    store["meta"] = m
    return store, header, summary


def _desc(lines: list) -> html.Div:
    """Render a tidy description box above a tab's table."""
    return html.Div(
        [html.P(line, style={"margin": "2px 0", "fontSize": "11px", "color": "#cccccc"})
         for line in lines],
        style={
            "backgroundColor": "#1e2126",
            "border": "1px solid #343a40",
            "borderRadius": "4px",
            "padding": "8px 12px",
            "marginBottom": "10px",
            "lineHeight": "1.6",
        }
    )


def _all_changes_cols():
    return [
        {"name": "Ticker",   "id": "ticker"},
        {"name": "Expiry",   "id": "expiry"},
        {"name": "Side",     "id": "side"},
        {"name": "Source",   "id": "source"},
        {"name": "Spot",     "id": "spot",       "type": "numeric", "format": PCT_FMT},
        {"name": "Strike",   "id": "strike_new", "type": "numeric", "format": PCT_FMT},
        {"name": "Δ OI",     "id": "oi_delta",   "type": "numeric", "format": INT_FMT},
        {"name": "Δ Vol",    "id": "vol_delta",  "type": "numeric", "format": INT_FMT},
        {"name": "Δ IV%",    "id": "iv_delta",   "type": "numeric", "format": PCT_FMT},
        {"name": "Δ Prem",   "id": "prem_delta", "type": "numeric", "format": MONEY_FMT},
        {"name": "Signals",  "id": "signal_count","type": "numeric"},
        {"name": "Signal",   "id": "signal"},
    ]


def _build_cumulative(store: dict) -> list:
    """
    Merge OI, volume, IV, and rotation rows into one ranked list.

    Conviction score per row:
        +1 for any OI delta
        +1 for any volume delta
        +1 for any IV delta
        +1 for being a strike rotation
        +1 bonus if both call and put changed on the same ticker+expiry

    Rows with more simultaneous signals rank higher.
    Within the same signal count, sorted by |Δ Prem| descending.
    """
    all_rows = {}  # key = (ticker, expiry, side, rank) → merged row

    def _absorb(source_key, rows_list):
        for r in rows_list:
            key = (r["ticker"], r["expiry"], r["side"], r.get("rank", "#1"))
            if key not in all_rows:
                all_rows[key] = {
                    "ticker":      r["ticker"],
                    "expiry":      r["expiry"],
                    "side":        r["side"],
                    "rank":        r.get("rank", "#1"),
                    "spot":        r.get("spot", 0),
                    "strike_new":  r.get("strike_new", 0),
                    "oi_delta":    0, "vol_delta":  0,
                    "iv_delta":    0, "prem_delta": 0,
                    "sources":     set(),
                    "signal":      r.get("signal", ""),
                }
            row = all_rows[key]
            row["sources"].add(source_key)
            # Take the non-zero value from whichever source has it
            for field in ("oi_delta", "vol_delta", "iv_delta", "prem_delta"):
                if r.get(field, 0) != 0:
                    row[field] = r[field]
            # Prefer the most informative signal (rotation > opening > silent)
            if r.get("signal") and "Rotation" in r.get("signal", ""):
                row["signal"] = r["signal"]
            elif r.get("signal") and row["signal"] in ("", "No Significant Change"):
                row["signal"] = r["signal"]

    _absorb("OI",       store.get("oi_changes",  []))
    _absorb("Vol",      store.get("vol_changes",  []))
    _absorb("IV",       store.get("iv_changes",   []))
    _absorb("Rotation", store.get("rotations",    []))

    # Score and flatten
    # Count how many other rows on the same ticker+expiry changed (cross-side bonus)
    ticker_expiry_counts = {}
    for key in all_rows:
        te = (key[0], key[1])
        ticker_expiry_counts[te] = ticker_expiry_counts.get(te, 0) + 1

    result = []
    for key, row in all_rows.items():
        te = (key[0], key[1])
        signal_count = (
            (1 if row["oi_delta"]  != 0 else 0)
            + (1 if row["vol_delta"] != 0 else 0)
            + (1 if abs(row["iv_delta"]) > 0.01 else 0)
            + (1 if "Rotation" in row["signal"] else 0)
            + (1 if ticker_expiry_counts.get(te, 1) > 1 else 0)  # cross-side bonus
        )
        result.append({
            **row,
            "source":       " + ".join(sorted(row["sources"])),
            "signal_count": signal_count,
            "abs_prem":     abs(row["prem_delta"]),
        })
        del result[-1]["sources"]

    result.sort(key=lambda r: (
        -r["signal_count"],
        # Within the same signal count, rank by combined normalised % change
        # so CF +109% OI beats TSLA +8% OI even if TSLA's raw delta is larger
        -(r.get("abs_oi_pct", 0) + r.get("abs_vol_pct", 0) + r.get("abs_iv", 0)),
        # Raw premium as final tiebreaker — filters out trivially small moves
        -r["abs_prem"],
    ))
    return result


@dash.callback(
    Output("delta-tab-content", "children"),
    Input("delta-tabs",  "value"),
    Input("delta-store", "data"),
)
def render_tab(tab, store):
    if not store:
        return html.P("Loading…", style={"color": "#aaa"})
    if "error" in store:
        return html.P(store["error"], style={"color": "#de3557"})

    def _empty(msg):
        return html.P(msg, style={"color": "#aaa", "fontStyle": "italic", "padding": "10px"})

    # ── All Changes (cumulative) ───────────────────────────────────────────
    if tab == "all":
        rows = _build_cumulative(store)
        if not rows:
            return _empty("No changes detected between these snapshots.")
        return html.Div([
            _desc([
                "⚡ All Changes — every contract that moved across OI, Volume, IV, or Strike, merged into one ranked list.",
                "Signals counts how many independent data points fired simultaneously on that contract (max 5).",
                "A score of 3–4 means OI, Volume, and IV all moved together — the strongest possible conviction.",
                "Within each signal tier, rows are ranked by combined normalised % change (Δ OI% + Δ Vol% + Δ IV%) "
                "so a small-cap like CF gaining +109% OI ranks above TSLA gaining +8% OI, even if TSLA's raw number is larger.",
                "Raw Δ Prem is the final tiebreaker to filter out trivially small moves.",
            ]),
            dash_table.DataTable(
                id="tbl-all",
                columns=_all_changes_cols(),
                data=rows,
                page_size=25,
                sort_action="native",
                hidden_columns=["abs_prem", "abs_oi_pct", "abs_vol_pct"],
                style_table={**TABLE_STYLE_TABLE, "fontSize": "11px"},
                style_cell=_CELL,
                style_header=_HEADER,
                style_data_conditional=_COND + [
                    # Highlight rows with 3+ signals
                    {"if": {"filter_query": "{signal_count} >= 3", "column_id": "signal_count"},
                     "color": "#FFD700", "fontWeight": "bold"},
                    {"if": {"filter_query": "{signal_count} = 2", "column_id": "signal_count"},
                     "color": "#ffffff", "fontWeight": "bold"},
                ],
            ),
        ])

    # ── OI Changes ────────────────────────────────────────────────────────
    if tab == "oi":
        rows = store.get("oi_changes", [])
        if not rows:
            return _empty("No OI changes detected between these snapshots.")
        return html.Div([
            _desc([
                "Open Interest = the total number of outstanding contracts that haven't been settled.",
                "A rising OI means new positions are being opened. Falling OI means positions are closing.",
                "Silent Accumulation (OI up, no matching volume) is the most telling signal — "
                "someone is building a position quietly, likely through block trades or pre-market activity.",
                "Sorted by Δ OI% (percentage change relative to prior snapshot), not raw count — "
                "so a small-cap gaining +109% OI correctly outranks a large-cap gaining +8%, "
                "even if the large-cap's absolute number is bigger. New contracts with no prior OI show as 999%.",
            ]),
            _table("tbl-oi", _oc_cols(), rows, "abs_oi_pct",
                   hidden=["abs_oi", "abs_vol", "abs_iv", "abs_oi_pct", "abs_vol_pct",
                           "strike_old",
                           "vol_old", "vol_new", "vol_delta", "vol_pct",
                           "iv_old", "iv_new",
                           "prem_old", "prem_new"]),
        ])

    # ── Volume Spikes ─────────────────────────────────────────────────────
    if tab == "vol":
        rows = store.get("vol_changes", [])
        if not rows:
            return _empty("No volume changes detected between these snapshots.")
        return html.Div([
            _desc([
                "Volume = the number of contracts that traded in this snapshot window.",
                "Unlike OI, volume resets daily and reflects real-time activity — it's the pulse of the market.",
                "A large volume spike with rising OI confirms new positions are opening aggressively.",
                "A large volume spike with falling OI means existing positions are being closed or rolled.",
                "Sorted by Δ Vol% (percentage change vs prior snapshot) — a micro-cap doubling its volume "
                "ranks above a mega-cap adding the same absolute contracts on a routine day.",
            ]),
            _table("tbl-vol", _oc_cols(), rows, "abs_vol_pct",
                   hidden=["abs_oi", "abs_vol", "abs_iv", "abs_oi_pct", "abs_vol_pct",
                           "strike_old",
                           "oi_old", "oi_new", "oi_pct",
                           "prem_old", "prem_new"]),
        ])

    # ── IV Moves ──────────────────────────────────────────────────────────
    if tab == "iv":
        rows = store.get("iv_changes", [])
        if not rows:
            return _empty("No IV changes detected between these snapshots.")
        return html.Div([
            _desc([
                "Implied Volatility (IV) = the market's expectation of future price movement, priced into the option.",
                "IV Expansion (gold) means the market is pricing in more uncertainty — "
                "often precedes a big move or reflects someone buying protection urgently.",
                "IV Compression (blue) means volatility expectations are falling — "
                "common after events resolve or when large sellers are writing options.",
                "IV moving WITHOUT volume or OI changes can signal that market makers are repricing risk "
                "ahead of a known catalyst (earnings, FDA date, macro event).",
                "Sorted by largest absolute Δ IV%.",
            ]),
            _table("tbl-iv", _oc_cols(), rows, "abs_iv",
                   hidden=["abs_oi", "abs_vol", "abs_iv", "abs_oi_pct", "abs_vol_pct",
                           "strike_old",
                           "oi_pct", "vol_pct",
                           "prem_old", "prem_new"]),
        ])

    # ── Strike Rotations ──────────────────────────────────────────────────
    if tab == "rotations":
        rows = store.get("rotations", [])
        if not rows:
            return _empty("No strike rotations — the dominant OI strike is the same in both snapshots.")
        return html.Div([
            _desc([
                "A Strike Rotation means the #1 (or #2 / #3) ranked contract by Open Interest has completely changed strikes.",
                "This is the clearest signal that institutional money moved — the dominant position didn't just grow, "
                "it shifted to a new target price.",
                "Old Strike → New Strike tells you the direction of that shift. "
                "A new strike further above spot = more aggressive bullish positioning. "
                "A new strike closer to spot = possibly taking profits or repositioning defensively.",
                "These are rare — treat each one as a high-conviction event worth investigating.",
            ]),
            _table("tbl-rot", _rot_cols(), rows),
        ])

    # ── Unusual Activity ──────────────────────────────────────────────────
    if tab == "unusual":
        rows = store.get("unusual", [])
        if not rows:
            return _empty("No unusual activity changes between these snapshots.")
        extra_cond = [
            {"if": {"filter_query": '{event} contains "ENTERED"',     "column_id": "event"}, "color": "#32a852", "fontWeight": "bold"},
            {"if": {"filter_query": '{event} contains "DROPPED"',     "column_id": "event"}, "color": "#de3557", "fontWeight": "bold"},
            {"if": {"filter_query": '{event} contains "ESCALATED"',   "column_id": "event"}, "color": "#FFD700", "fontWeight": "bold"},
            {"if": {"filter_query": '{event} contains "DE-ESCALATED"',"column_id": "event"}, "color": "#aaaaff", "fontWeight": "bold"},
        ]
        return html.Div([
            _desc([
                "Unusual activity tracks contracts where Volume/OI ratio exceeded the threshold set in query_options.py.",
                "🆕 ENTERED = a contract just crossed the unusual threshold for the first time — "
                "fresh aggressive activity on a strike that wasn't previously notable.",
                "❌ DROPPED = a contract fell back below the threshold — the unusual volume was likely "
                "a one-time event that didn't sustain.",
                "⬆ ESCALATED = the multiplier increased (e.g. 5-7x → 10-20x) — activity on this contract "
                "is accelerating, not just holding steady.",
                "⬇ DE-ESCALATED = the ratio pulled back but the position is still flagged.",
            ]),
            dash_table.DataTable(
                id="tbl-unusual", columns=_uv_cols(), data=rows,
                page_size=25, sort_action="native",
                style_table={**TABLE_STYLE_TABLE, "fontSize": "11px"},
                style_cell=_CELL, style_header=_HEADER,
                style_data_conditional=_COND + extra_cond,
            ),
        ])

    # ── Market Structure ──────────────────────────────────────────────────
    if tab == "ms":
        rows = store.get("ms_changes", [])
        if not rows:
            return _empty("No market structure changes between these snapshots.")
        extra_cond = [
            {"if": {"filter_query": '{event} contains "FLIP"',    "column_id": "event"}, "color": "#FFD700", "fontWeight": "bold"},
            {"if": {"filter_query": '{event} contains "ENTERED"', "column_id": "event"}, "color": "#32a852", "fontWeight": "bold"},
            {"if": {"filter_query": '{event} contains "DROPPED"', "column_id": "event"}, "color": "#de3557", "fontWeight": "bold"},
        ]
        return html.Div([
            _desc([
                "Market Structure tracks the top-ranked play for each ticker across the market_structure_report table.",
                "🔄 FLIP = the structure for a ticker reversed between snapshots (BULLISH ↔ BEARISH). "
                "This is the highest-priority event — the dominant positioning completely changed direction.",
                "🆕 ENTERED = a ticker just qualified for the top plays list. "
                "New entries often mean fresh positioning is building rapidly.",
                "❌ DROPPED = a ticker fell off the top plays list. "
                "Could mean the position unwound, expired, or a stronger play emerged.",
                "📈 / 📉 SCORE CHANGE = same direction, but the conviction score changed — "
                "useful for tracking whether a play is strengthening or fading over time.",
            ]),
            dash_table.DataTable(
                id="tbl-ms", columns=_ms_cols(), data=rows,
                page_size=25, sort_action="native",
                style_table={**TABLE_STYLE_TABLE, "fontSize": "11px"},
                style_cell=_CELL, style_header=_HEADER,
                style_data_conditional=_COND + extra_cond,
            ),
        ])

    return html.P("Unknown tab.", style={"color": "#aaa"})