"""
OI Change page — reads the pre-computed snapshot_diff table.

Sorted by default on 'oi_imbalance': abs(call_oi_delta - put_oi_delta).
This surfaces tickers where one side is building hard while the other is
flat — e.g. +40,000 call OI / 0 put OI scores identically to −40,000
call OI / 0 put OI on the imbalance axis, and both land at the top.
The sign of Net OI Δ tells you the direction instantly.
"""

import logging
import sqlite3

import dash
import pandas as pd
from dash import html, dcc, dash_table, Input, Output
from dash.dash_table.Format import Format, Group, Scheme, Symbol, Sign

from option_project_x.themes.app_theme import (
    TABLE_STYLE_CELL,
    TABLE_STYLE_HEADER,
    TABLE_STYLE_TABLE,
    ThemeColors,
)
from option_project_x.scripts.db_utils import get_latest_db

logger = logging.getLogger(__name__)

dash.register_page(__name__, path="/snapshot-diff", name="OI Change")

# ── Format helpers ────────────────────────────────────────────────────────────

INT_FMT  = Format(group=Group.yes)
PCT_FMT  = Format(scheme=Scheme.fixed, precision=2)

DTE_BUCKETS = [
    (0,   30,  "≤ 30d"),
    (31,  90,  "31–90d"),
    (91,  180, "91–180d"),
    (181, 999, "180d+"),
]


def _dte_bucket(dte):
    if dte is None:
        return "—"
    for lo, hi, label in DTE_BUCKETS:
        if lo <= dte <= hi:
            return label
    return "180d+"


# ── Data loading ──────────────────────────────────────────────────────────────

def load_diff() -> pd.DataFrame:
    try:
        db_path = get_latest_db()
    except FileNotFoundError as e:
        logger.warning(str(e))
        return pd.DataFrame()

    try:
        with sqlite3.connect(str(db_path)) as conn:
            df = pd.read_sql_query(
                """
                SELECT
                    ticker,
                    expiration_date,
                    sector,
                    industry,
                    days_to_expiry,
                    snapshot_prev,
                    snapshot_curr,
                    computed_at,
                    spot_prev,
                    spot_curr,
                    spot_chg_pct,
                    call_oi_prev,
                    call_oi_curr,
                    call_oi_delta,
                    put_oi_prev,
                    put_oi_curr,
                    put_oi_delta
                FROM snapshot_diff
                """,
                conn,
            )
    except Exception as e:
        logger.error(f"snapshot_diff query failed: {e}")
        return pd.DataFrame()

    if df.empty:
        return df

    # ── Lightweight derived columns ───────────────────────────────────────
    df["dte_bucket"] = df["days_to_expiry"].apply(_dte_bucket)

    # Net OI delta: positive = calls built more than puts (bullish lean)
    df["net_oi_delta"] = df["call_oi_delta"].fillna(0) - df["put_oi_delta"].fillna(0)

    # Imbalance: how lopsided is the OI change between the two sides?
    # abs(call_delta - put_delta) — max when one side moves a lot and the
    # other is flat. This is the primary sort key.
    df["oi_imbalance"] = df["net_oi_delta"].abs()

    # Dominance side label for conditional cell coloring
    call_abs = df["call_oi_delta"].fillna(0).abs()
    put_abs  = df["put_oi_delta"].fillna(0).abs()
    df["oi_dominance_side"] = "BALANCED"
    df.loc[call_abs > put_abs, "oi_dominance_side"] = "CALL"
    df.loc[put_abs  > call_abs, "oi_dominance_side"] = "PUT"

    bigger  = pd.concat([call_abs, put_abs], axis=1).max(axis=1)
    smaller = pd.concat([call_abs, put_abs], axis=1).min(axis=1)
    df["oi_dominance_ratio"] = (bigger / smaller.replace(0, 1)).round(2)

    return df


# ── Table columns ─────────────────────────────────────────────────────────────

OI_COLS = [
    {"name": "Ticker",     "id": "ticker"},
    {"name": "Expiry",     "id": "expiration_date"},
    {"name": "DTE",        "id": "days_to_expiry",  "type": "numeric"},
    {"name": "Sector",     "id": "sector"},
    {"name": "C-OI Δ",     "id": "call_oi_delta",   "type": "numeric", "format": INT_FMT},
    {"name": "P-OI Δ",     "id": "put_oi_delta",    "type": "numeric", "format": INT_FMT},
    {"name": "Net OI Δ",   "id": "net_oi_delta",    "type": "numeric", "format": INT_FMT},
]


# ── Shared table style ────────────────────────────────────────────────────────

_CELL = {
    **TABLE_STYLE_CELL,
    "fontSize": "11px",
    "padding": "4px 6px",
    "textAlign": "center",
    "height": "26px",
    "color": "#ffffff",
    "backgroundColor": "transparent",
}

_HEADER = {
    **TABLE_STYLE_HEADER,
    "fontSize": "10px",
    "padding": "4px 6px",
    "height": "24px",
    "fontWeight": "bold",
    "color": "#ffffff",
}

_CONDITIONAL = [
    # Selection
    {"if": {"state": "active"},   "border": "1px solid #8A2BE2", "outline": "none", "backgroundColor": "transparent"},
    {"if": {"state": "selected"}, "border": "1px solid #8A2BE2", "outline": "none", "backgroundColor": "transparent"},

    # Call OI delta — green = calls building, red = calls bleeding
    {"if": {"filter_query": "{call_oi_delta} > 0", "column_id": "call_oi_delta"}, "color": "#7CFC98", "fontWeight": "600"},
    {"if": {"filter_query": "{call_oi_delta} < 0", "column_id": "call_oi_delta"}, "color": "#FF8DA1"},

    # Put OI delta — inverse logic: put OI building is bearish (red), bleeding is bullish (green)
    {"if": {"filter_query": "{put_oi_delta} > 0", "column_id": "put_oi_delta"}, "color": "#FF8DA1", "fontWeight": "600"},
    {"if": {"filter_query": "{put_oi_delta} < 0", "column_id": "put_oi_delta"}, "color": "#7CFC98"},

    # Net OI delta — positive (call-dominated) = green, negative (put-dominated) = red
    {"if": {"filter_query": "{net_oi_delta} > 0", "column_id": "net_oi_delta"}, "color": "#7CFC98", "fontWeight": "bold"},
    {"if": {"filter_query": "{net_oi_delta} < 0", "column_id": "net_oi_delta"}, "color": "#FF8DA1", "fontWeight": "bold"},

    # Spot change
    {"if": {"filter_query": "{spot_chg_pct} > 0", "column_id": "spot_chg_pct"}, "color": "#7CFC98"},
    {"if": {"filter_query": "{spot_chg_pct} < 0", "column_id": "spot_chg_pct"}, "color": "#FF8DA1"},

    # Background highlight on the dominant side cell when ratio ≥ 2x
    {
        "if": {"filter_query": '{oi_dominance_side} = "CALL" && {oi_dominance_ratio} >= 2', "column_id": "call_oi_delta"},
        "backgroundColor": "rgba(124, 252, 152, 0.15)",
        "border": "1px solid rgba(124, 252, 152, 0.5)",
        "fontWeight": "bold",
    },
    {
        "if": {"filter_query": '{oi_dominance_side} = "PUT" && {oi_dominance_ratio} >= 2', "column_id": "put_oi_delta"},
        "backgroundColor": "rgba(255, 141, 161, 0.15)",
        "border": "1px solid rgba(255, 141, 161, 0.5)",
        "fontWeight": "bold",
    },
]


# ═════════════════════════════════════════════════════════════════════════════
# LAYOUT
# ═════════════════════════════════════════════════════════════════════════════

layout = html.Div(
    [
        html.H2(
            "OI Change",
            style={"textAlign": "center", "color": ThemeColors.TEXT_PRIMARY, "marginBottom": "6px"},
        ),

        html.Div(
            id="sd-meta",
            style={"textAlign": "center", "fontSize": "11px", "color": "#9ca3af", "marginBottom": "16px"},
        ),

        html.Div(
            [
                dcc.Input(
                    id="sd-search",
                    type="text",
                    placeholder="Filter ticker…",
                    debounce=True,
                    style={
                        "width": "140px", "padding": "6px 8px", "fontSize": "12px",
                        "borderRadius": "4px", "border": "1px solid #495057",
                        "backgroundColor": "#495057", "color": "white", "marginRight": "12px",
                    },
                ),
                dcc.Dropdown(
                    id="sd-sector-filter",
                    options=[],
                    placeholder="All sectors",
                    clearable=True,
                    style={"width": "190px", "fontSize": "11px", "color": "#000", "marginRight": "12px"},
                ),
                dcc.Dropdown(
                    id="sd-dte-filter",
                    options=[{"label": b, "value": b} for _, _, b in DTE_BUCKETS],
                    placeholder="All DTE buckets",
                    clearable=True,
                    style={"width": "150px", "fontSize": "11px", "color": "#000"},
                ),
            ],
            style={"display": "flex", "alignItems": "center", "marginBottom": "14px"},
        ),

        html.Div(
            children=[
                dash_table.DataTable(
                    id="sd-table-oi",
                    columns=OI_COLS,
                    data=[],
                    page_size=30,
                    sort_action="native",
                    sort_mode="multi",
                    filter_action="native",
                    style_table={**TABLE_STYLE_TABLE, "fontSize": "11px"},
                    style_cell=_CELL,
                    style_header=_HEADER,
                    style_data_conditional=_CONDITIONAL,
                    # Hidden helper columns (used only for conditional formatting)
                    hidden_columns=["oi_dominance_side", "oi_dominance_ratio", "oi_imbalance"],
                )
            ],
            className="panel",
            style={"padding": "12px"},
        ),
    ],
    style={"padding": "15px"},
)


# ═════════════════════════════════════════════════════════════════════════════
# CALLBACKS
# ═════════════════════════════════════════════════════════════════════════════

@dash.callback(
    Output("sd-sector-filter", "options"),
    Output("sd-meta", "children"),
    Input("sd-search", "value"),
)
def populate_filters(_):
    df = load_diff()
    if df.empty:
        return [], "No snapshot_diff data found — run query_options.py first."

    sectors = sorted(df["sector"].dropna().unique())
    opts = [{"label": s, "value": s} for s in sectors]

    prev = df["snapshot_prev"].iloc[0] if "snapshot_prev" in df else "—"
    curr = df["snapshot_curr"].iloc[0] if "snapshot_curr" in df else "—"
    ts   = df["computed_at"].iloc[0]   if "computed_at"   in df else "—"
    meta = f"Comparing  {prev}  →  {curr}  ·  computed {ts}  ·  {len(df):,} rows"
    return opts, meta


def _apply_filters(df, search, sector, dte_bucket):
    if search:
        df = df[df["ticker"].str.upper().str.contains(search.upper(), na=False)]
    if sector:
        df = df[df["sector"] == sector]
    if dte_bucket:
        df = df[df["dte_bucket"] == dte_bucket]
    return df


@dash.callback(
    Output("sd-table-oi", "data"),
    Input("sd-search",       "value"),
    Input("sd-sector-filter","value"),
    Input("sd-dte-filter",   "value"),
)
def update_oi_table(search, sector, dte_bucket):
    df = load_diff()
    if df.empty:
        return []

    df = _apply_filters(df, search or "", sector, dte_bucket)

    # Default sort: largest OI imbalance first (one side huge, other flat)
    df = df.sort_values("oi_imbalance", ascending=False)

    return df.to_dict("records")