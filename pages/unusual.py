import logging

import dash
import pandas as pd
import sqlite3

from dash import html, dcc, Input, Output, State
from dash import dash_table
from dash.dash_table.Format import Format, Group, Scheme, Symbol

from option_project_x.scripts.utils import make_option_chain_figure
from option_project_x.scripts.db_utils import get_latest_db
from option_project_x.themes.app_theme import (
    UNUSUAL_STYLE_TABLE,
    UNUSUAL_STYLE_CELL,
    UNUSUAL_STYLE_CELL_CONDITIONAL,
    UNUSUAL_STYLE_HEADER,
    UNUSUAL_STYLE_DATA_CONDITIONAL,
    placeholder_fig,
    ThemeColors,
)

dash.register_page(__name__, path="/unusual", name="Unusual Volume")

logger = logging.getLogger(__name__)

MONEY_FMT = Format(
    symbol=Symbol.yes,
    symbol_prefix="$",
    group=Group.yes,
    group_delimiter=",",
    scheme=Scheme.fixed,
    precision=0,
)

# Ordered for display in the multiplier badge / sort
UNUSUALNESS_ORDER = ["4-5x", "5-7x", "7-10x", "10-20x", "20-40x", "40-60x", "60x"]


def get_unusual_data() -> pd.DataFrame:
    """
    Pull every unusual volume row, join spot price, compute vol/OI ratio and DTE.
    Sorted by total premium spent descending — no custom scoring needed.
    """
    try:
        db_path = get_latest_db()
    except FileNotFoundError as e:
        logger.warning(str(e))
        return pd.DataFrame()

    try:
        conn = sqlite3.connect(str(db_path))
        df = pd.read_sql_query(
            """
            SELECT
                u.ticker,
                u.expiration_date,
                u.side,
                u.strike,
                u.volume,
                u.openInterest,
                u.unusualness,
                u.total_spent,
                oc.spot_price
            FROM unusual_volume_report u
            LEFT JOIN option_chain oc
              ON u.ticker        = oc.ticker
             AND u.expiration_date = oc.expiration_date
            """,
            conn,
        )
        conn.close()
    except Exception as e:
        logger.error(f"Failed loading unusual data: {e}")
        return pd.DataFrame()

    if df.empty:
        return df

    # ── Types ────────────────────────────────────────────────────────────
    df["expiration_date"] = pd.to_datetime(df["expiration_date"], errors="coerce")
    df["total_spent"]     = pd.to_numeric(df["total_spent"],     errors="coerce").fillna(0)
    df["volume"]          = pd.to_numeric(df["volume"],          errors="coerce").fillna(0).astype(int)
    df["openInterest"]    = pd.to_numeric(df["openInterest"],    errors="coerce").fillna(0).astype(int)
    df["strike"]          = pd.to_numeric(df["strike"],          errors="coerce")
    df["spot_price"]      = pd.to_numeric(df["spot_price"],      errors="coerce")
    df["side"]            = df["side"].str.strip().str.upper()

    # ── DTE (calendar days) ──────────────────────────────────────────────
    today = pd.Timestamp.today().normalize()
    df["DTE"] = (df["expiration_date"] - today).dt.days.clip(lower=0)

    # ── Vol / OI ratio ───────────────────────────────────────────────────
    df["vol_oi"] = (
        df["volume"] / df["openInterest"].replace(0, float("nan"))
    ).round(1)

    # ── Strike distance from spot (%) ────────────────────────────────────
    df["strike_pct"] = (
        (df["strike"] / df["spot_price"].replace(0, float("nan")) - 1) * 100
    ).round(2)

    # ── Unusualness sort key ─────────────────────────────────────────────
    order_map = {v: i for i, v in enumerate(UNUSUALNESS_ORDER)}
    df["_ux_rank"] = df["unusualness"].map(order_map).fillna(-1)

    # ── Format after date math ───────────────────────────────────────────
    df["expiration_date"] = df["expiration_date"].dt.strftime("%Y-%m-%d")

    # Sort: biggest premium first
    df = df.sort_values("total_spent", ascending=False).reset_index(drop=True)

    return df


# ── Layout ────────────────────────────────────────────────────────────────────

def layout():
    return html.Div(
        [
            # Controls row
            html.Div(
                [
                    dcc.Input(
                        id="uv-ticker-filter",
                        type="text",
                        placeholder="Filter ticker…",
                        debounce=True,
                        style={"width": "160px", "marginRight": "12px"},
                    ),
                    dcc.Dropdown(
                        id="uv-side-filter",
                        options=[
                            {"label": "All sides", "value": "ALL"},
                            {"label": "Calls only",  "value": "CALL"},
                            {"label": "Puts only",   "value": "PUT"},
                        ],
                        value="ALL",
                        clearable=False,
                        style={"width": "160px", "marginRight": "12px"},
                    ),
                    dcc.Dropdown(
                        id="uv-min-mult",
                        options=[{"label": f"≥ {v}", "value": v} for v in UNUSUALNESS_ORDER],
                        value="4-5x",
                        clearable=False,
                        placeholder="Min multiplier",
                        style={"width": "160px"},
                    ),
                ],
                style={"display": "flex", "alignItems": "center", "marginBottom": "12px"},
            ),

            # Main content: table + preview
            html.Div(
                [
                    # ── Left: table ──────────────────────────────────────
                    html.Div(
                        [
                            dash_table.DataTable(
                                id="uv-table",
                                columns=[
                                    {"name": "Ticker",     "id": "ticker"},
                                    {"name": "Expiry",     "id": "expiration_date"},
                                    {"name": "DTE",        "id": "DTE",        "type": "numeric"},
                                    {"name": "Side",       "id": "side"},
                                    {
                                        "name": "Strike",
                                        "id": "strike",
                                        "type": "numeric",
                                        "format": Format(scheme=Scheme.fixed, precision=2),
                                    },
                                    {
                                        "name": "Spot",
                                        "id": "spot_price",
                                        "type": "numeric",
                                        "format": Format(scheme=Scheme.fixed, precision=2),
                                    },
                                    {
                                        "name": "Strk Δ%",
                                        "id": "strike_pct",
                                        "type": "numeric",
                                        "format": Format(scheme=Scheme.fixed, precision=2),
                                    },
                                    {
                                        "name": "Volume",
                                        "id": "volume",
                                        "type": "numeric",
                                        "format": Format(group=Group.yes),
                                    },
                                    {
                                        "name": "OI",
                                        "id": "openInterest",
                                        "type": "numeric",
                                        "format": Format(group=Group.yes),
                                    },
                                    {
                                        "name": "Vol/OI",
                                        "id": "vol_oi",
                                        "type": "numeric",
                                        "format": Format(scheme=Scheme.fixed, precision=1),
                                    },
                                    {"name": "Mult",       "id": "unusualness"},
                                    {
                                        "name": "Premium",
                                        "id": "total_spent",
                                        "type": "numeric",
                                        "format": MONEY_FMT,
                                    },
                                ],
                                data=[],
                                page_size=25,
                                sort_action="native",
                                sort_mode="multi",
                                sort_by=[{"column_id": "total_spent", "direction": "desc"}],
                                style_table=UNUSUAL_STYLE_TABLE,
                                style_cell=UNUSUAL_STYLE_CELL,
                                style_cell_conditional=UNUSUAL_STYLE_CELL_CONDITIONAL,
                                style_header=UNUSUAL_STYLE_HEADER,
                                style_data_conditional=UNUSUAL_STYLE_DATA_CONDITIONAL + [
                                    # Side colours
                                    {
                                        "if": {"filter_query": '{side} = "CALL"', "column_id": "side"},
                                        "color": "#7CFC98",
                                        "fontWeight": "bold",
                                    },
                                    {
                                        "if": {"filter_query": '{side} = "PUT"', "column_id": "side"},
                                        "color": "#FF8DA1",
                                        "fontWeight": "bold",
                                    },
                                    # Strike above spot (call OTM) → green tint
                                    {
                                        "if": {
                                            "filter_query": "{strike_pct} > 0",
                                            "column_id": "strike_pct",
                                        },
                                        "color": "#7CFC98",
                                    },
                                    # Strike below spot → red tint
                                    {
                                        "if": {
                                            "filter_query": "{strike_pct} < 0",
                                            "column_id": "strike_pct",
                                        },
                                        "color": "#FF8DA1",
                                    },
                                    # High multiplier highlight
                                    {
                                        "if": {
                                            "filter_query": '{unusualness} = "60x"',
                                            "column_id": "unusualness",
                                        },
                                        "color": "#FFD700",
                                        "fontWeight": "bold",
                                    },
                                    {
                                        "if": {
                                            "filter_query": '{unusualness} = "40-60x"',
                                            "column_id": "unusualness",
                                        },
                                        "color": "#FFA500",
                                        "fontWeight": "bold",
                                    },
                                    # Big premium highlight
                                    {
                                        "if": {
                                            "filter_query": "{total_spent} >= 10000000",
                                            "column_id": "total_spent",
                                        },
                                        "color": "#FFD700",
                                        "fontWeight": "bold",
                                    },
                                ],
                            )
                        ],
                        className="panel",
                        style={"flex": "1.4", "paddingRight": "20px"},
                    ),

                    # ── Right: chain preview ─────────────────────────────
                    html.Div(
                        [
                            html.H3("Ticker Preview", style={"textAlign": "center"}),
                            dcc.Graph(
                                id="uv-preview-graph",
                                figure=placeholder_fig("Click a row to preview the chain"),
                                config={"displayModeBar": False},
                            ),
                        ],
                        className="panel",
                        style={"flex": "1", "paddingLeft": "20px"},
                    ),
                ],
                style={"display": "flex", "alignItems": "flex-start"},
            ),
        ],
        style={"padding": "20px"},
    )


# ── Callbacks ─────────────────────────────────────────────────────────────────

@dash.callback(
    Output("uv-table", "data"),
    Input("uv-ticker-filter", "value"),
    Input("uv-side-filter",   "value"),
    Input("uv-min-mult",      "value"),
)
def update_table(ticker_filter, side_filter, min_mult):
    df = get_unusual_data()
    if df.empty:
        return []

    # Minimum multiplier filter
    if min_mult and min_mult in UNUSUALNESS_ORDER:
        min_rank = UNUSUALNESS_ORDER.index(min_mult)
        df = df[df["_ux_rank"] >= min_rank]

    # Side filter
    if side_filter and side_filter != "ALL":
        df = df[df["side"] == side_filter]

    # Ticker search
    if ticker_filter:
        term = ticker_filter.strip().upper()
        df = df[df["ticker"].str.upper().str.contains(term, na=False)]

    return df.to_dict("records")


@dash.callback(
    Output("uv-preview-graph", "figure"),
    Input("uv-table", "active_cell"),
    State("uv-table", "data"),
    State("uv-table", "page_current"),
    State("uv-table", "page_size"),
    prevent_initial_call=True,
)
def preview_chain(active_cell, rows, page_current, page_size):
    if not active_cell or not rows:
        return placeholder_fig("Click a row to preview the chain")

    page_current = page_current or 0
    page_size    = page_size    or 25
    abs_idx      = page_current * page_size + active_cell["row"]

    if abs_idx < 0 or abs_idx >= len(rows):
        return placeholder_fig("Click a row to preview the chain")

    row    = rows[abs_idx]
    symbol = row.get("ticker")
    expiry = row.get("expiration_date")

    if not symbol:
        return placeholder_fig("Click a row to preview the chain")

    try:
        return make_option_chain_figure(
            symbol=symbol,
            show_unusual=True,
            highlight_expiry=expiry,
            view_mode="premium",
        )
    except Exception:
        return placeholder_fig(f"Error loading {symbol}")