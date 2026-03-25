"""
Top Plays page – premium displacement + imbalance ranking.

Two signals drive rank:

  1. DISPLACEMENT SCORE
     For each of the top-3 call and top-3 put strikes (ranked by OI),
     compute (strike / spot − 1) × premium and sum all six terms.
       • Positive total  → BULLISH (net premium sits above spot)
       • Negative total  → BEARISH (net premium sits below spot)
     This rewards the VKTX / NTNX / MSFT pattern where even the largest
     PUT strikes are well above spot, making 3–4 of 6 contracts above-spot
     by a wide margin.

  2. IMBALANCE SCORE
     abs(total_call_prem − total_put_prem) / (total + 1), range 0→1.
     Rewards the UUUU pattern where one side dwarfs the other (~$50M calls
     vs ~$370k puts → imbalance ≈ 0.986).

Final rank:
  score = abs(displacement) × imbalance_boost × total_prem_boost × dte_factor

  imbalance_boost  = 1 + 0.80 × imbalance_pct_rank   (up to +80%)
  total_prem_boost = 1 + 0.40 × total_prem_pct_rank   (up to +40%)
  dte_factor       = 1 + 0.30 × dte_pct_rank          (up to +30%)
"""

import logging
from pathlib import Path

import dash
import numpy as np
import pandas as pd
import sqlite3
import dash_bootstrap_components as dbc  # <-- ADD THIS IMPORT
from dash import html, dcc, dash_table, Input, Output, State
from dash.dash_table.Format import Format, Group, Scheme, Symbol

from option_project_x.themes.app_theme import (
    TABLE_STYLE_CELL,
    TABLE_STYLE_HEADER,
    TABLE_STYLE_DATA_CONDITIONAL,
    TABLE_STYLE_TABLE,
    placeholder_fig,
    ThemeColors
)
from option_project_x.scripts.utils import make_option_chain_figure
from option_project_x.scripts.db_utils import get_latest_db

logger = logging.getLogger(__name__)

dash.register_page(__name__, path="/market-structure", name="Top Plays")

MONTH_NAMES = {
    '01': 'Jan', '02': 'Feb', '03': 'Mar', '04': 'Apr',
    '05': 'May', '06': 'Jun', '07': 'Jul', '08': 'Aug',
    '09': 'Sep', '10': 'Oct', '11': 'Nov', '12': 'Dec'
}

MONEY_FMT = Format(
    symbol=Symbol.yes,
    symbol_prefix='$',
    group=Group.yes,
    group_delimiter=',',
    scheme=Scheme.fixed,
    precision=0
)


def format_month_display(yyyy_mm: str) -> str:
    try:
        year, month = yyyy_mm.split('-')
        return f"{MONTH_NAMES.get(month, month)} {year}"
    except (ValueError, AttributeError):
        return str(yyyy_mm)


def load_market_structure() -> pd.DataFrame:
    """
    Load and rank option chain data using displacement + imbalance signals.
    See module docstring for formula details.
    """
    try:
        db_path = get_latest_db()
    except FileNotFoundError as e:
        logger.warning(str(e))
        return pd.DataFrame()

    MIN_DTE_FOR_TOP_PLAYS = 30
    MIN_SIDE_OI = 5000

    try:
        with sqlite3.connect(str(db_path)) as conn:
            df = pd.read_sql_query(
                f"""
                SELECT
                  ms.ticker           AS symbol,
                  ms.expiration_date,
                  ms.days_to_expiry,
                  ms.pairedness,
                  ms.pct_diff,
                  ms.avg_oi,
                  ms.final_score,

                  oc.spot_price,
                  oc.call_OI_sum,
                  oc.put_OI_sum,

                  -- Top-3 call strikes + premiums (by OI)
                  oc.call_strike_OI,       oc.call_premium_OI,
                  oc.call_strike_OI_2nd,   oc.call_premium_OI_2nd,
                  oc.call_strike_OI_3rd,   oc.call_premium_OI_3rd,

                  -- Top-3 put strikes + premiums (by OI)
                  oc.put_strike_OI,        oc.put_premium_OI,
                  oc.put_strike_OI_2nd,    oc.put_premium_OI_2nd,
                  oc.put_strike_OI_3rd,    oc.put_premium_OI_3rd

                FROM market_structure_report ms
                LEFT JOIN option_chain oc
                  ON ms.ticker = oc.ticker
                 AND ms.expiration_date = oc.expiration_date
                WHERE ms.days_to_expiry >= {MIN_DTE_FOR_TOP_PLAYS}
                  AND (oc.call_OI_sum >= {MIN_SIDE_OI} OR oc.put_OI_sum >= {MIN_SIDE_OI})
                """,
                conn,
                parse_dates=["expiration_date"]
            )
    except Exception as e:
        logger.error(f"Failed to load market structure data: {e}")
        return pd.DataFrame()

    if df.empty:
        return df

    df["expiration_date"] = df["expiration_date"].dt.strftime("%Y-%m-%d")

    prem_cols = [
        "call_premium_OI", "call_premium_OI_2nd", "call_premium_OI_3rd",
        "put_premium_OI", "put_premium_OI_2nd", "put_premium_OI_3rd",
    ]
    strike_cols = [
        "call_strike_OI", "call_strike_OI_2nd", "call_strike_OI_3rd",
        "put_strike_OI", "put_strike_OI_2nd", "put_strike_OI_3rd",
    ]
    for c in prem_cols + strike_cols:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0)

    spot = pd.to_numeric(df["spot_price"], errors="coerce").replace(0, np.nan)

    def displacement(strike_col, prem_col):
        return ((df[strike_col] / spot) - 1.0) * df[prem_col]

    displacement_score = (
        displacement("call_strike_OI", "call_premium_OI")
        + displacement("call_strike_OI_2nd", "call_premium_OI_2nd")
        + displacement("call_strike_OI_3rd", "call_premium_OI_3rd")
        + displacement("put_strike_OI", "put_premium_OI")
        + displacement("put_strike_OI_2nd", "put_premium_OI_2nd")
        + displacement("put_strike_OI_3rd", "put_premium_OI_3rd")
    ).fillna(0.0)

    df["structure"] = np.where(displacement_score >= 0, "BULLISH", "BEARISH")

    total_call_prem = (
        df["call_premium_OI"] + df["call_premium_OI_2nd"] + df["call_premium_OI_3rd"]
    )
    total_put_prem = (
        df["put_premium_OI"] + df["put_premium_OI_2nd"] + df["put_premium_OI_3rd"]
    )
    total_prem = total_call_prem + total_put_prem

    imbalance = (
        (total_call_prem - total_put_prem).abs() / total_prem.replace(0, np.nan)
    ).fillna(0.0)

    disp_abs_rank = displacement_score.abs().rank(pct=True).fillna(0.0)
    imbal_rank = imbalance.rank(pct=True).fillna(0.0)
    total_prem_rank = total_prem.rank(pct=True).fillna(0.0)
    dte_rank = df["days_to_expiry"].rank(pct=True).fillna(0.0)

    imbalance_boost = 1.0 + 0.80 * imbal_rank
    total_prem_boost = 1.0 + 0.40 * total_prem_rank
    dte_factor = 1.0 + 0.30 * dte_rank

    score = (
        displacement_score.abs()
        * imbalance_boost
        * total_prem_boost
        * dte_factor
    )

    df["score_for_rank"] = score
    df["rank_numeric"] = score.rank(method="first", ascending=False).astype(int)
    df["final_rank"] = "#" + df["rank_numeric"].astype(str)

    df["total_call_prem"] = total_call_prem
    df["total_put_prem"] = total_put_prem
    df["imbalance_pct"] = (imbalance * 100).round(1)
    df["displacement_score"] = displacement_score

    # NEW: side-aware imbalance helpers for sorting
    df["call_imbalance_pct"] = np.where(
        total_call_prem > total_put_prem,
        (imbalance * 100).round(1),
        0.0
    )
    df["put_imbalance_pct"] = np.where(
        total_put_prem > total_call_prem,
        (imbalance * 100).round(1),
        0.0
    )
    df["imbalance_side"] = np.where(
        total_call_prem > total_put_prem,
        "CALL",
        np.where(total_put_prem > total_call_prem, "PUT", "BAL")
    )

    return df.sort_values("rank_numeric").reset_index(drop=True)


def get_month_options(df: pd.DataFrame, search_filter: str) -> list:
    if df.empty:
        return []

    search_up = search_filter.upper()
    if search_up:
        df = df[df["symbol"].str.upper().str.contains(search_up, na=False)]

    if df.empty:
        return []

    months = df["expiration_date"].str[:7].unique()
    return [{"label": format_month_display(m), "value": m} for m in sorted(months)]


def filter_data(df: pd.DataFrame, search_str: str, month_str: str) -> pd.DataFrame:
    if df.empty:
        return df

    search_up = search_str.upper()
    if search_up:
        df = df[df["symbol"].str.upper().str.contains(search_up, na=False)]

    if month_str:
        df = df[df["expiration_date"].str.startswith(month_str)]

    return df


# ══════════════════════════════════════════════════════════════════════════════
# LAYOUT - NOW WITH TOGGLE BUTTONS
# ══════════════════════════════════════════════════════════════════════════════

layout = html.Div([
    html.Div([
        html.H2("Top Plays - Premium Ranking", style={
            "textAlign": "center",
            "color": ThemeColors.TEXT_PRIMARY,
            "marginBottom": "15px"
        }),

        dcc.Store(id="ms-sort-mode", data="rank"),

        html.Div([
            # LEFT SIDEBAR
            html.Div([
                html.H3("Controls", style={
                    "color": ThemeColors.TEXT_PRIMARY,
                    "fontSize": "15px",
                    "marginBottom": "12px",
                    "textAlign": "center"
                }),

                html.Label("Search", style={
                    "fontSize": "12px",
                    "color": ThemeColors.TEXT_PRIMARY,
                    "marginBottom": "4px",
                    "display": "block"
                }),
                dcc.Input(
                    id="ms-search",
                    type="text",
                    placeholder="Ticker...",
                    debounce=True,
                    style={
                        "width": "100%",
                        "padding": "6px 8px",
                        "fontSize": "12px",
                        "borderRadius": "4px",
                        "border": "1px solid #495057",
                        "backgroundColor": "#495057",
                        "color": "white",
                        "marginBottom": "12px"
                    }
                ),

                html.Label("Month", style={
                    "fontSize": "12px",
                    "color": ThemeColors.TEXT_PRIMARY,
                    "marginBottom": "4px",
                    "display": "block"
                }),
                dcc.Dropdown(
                    id="ms-month-dropdown",
                    options=[],
                    placeholder="All months",
                    clearable=True,
                    style={
                        "width": "100%",
                        "fontSize": "11px",
                        "color": "#000000",
                        "marginBottom": "12px"
                    }
                ),

                html.Label("Preview", style={
                    "fontSize": "12px",
                    "color": ThemeColors.TEXT_PRIMARY,
                    "marginBottom": "4px",
                    "display": "block"
                }),
                dbc.ButtonGroup([
                    dbc.Button(
                        "OI",
                        id="ms-btn-oi-view",
                        color="secondary",
                        size="sm",
                        style={"width": "50%"}
                    ),
                    dbc.Button(
                        "Premium",
                        id="ms-btn-premium-view",
                        color="primary",
                        size="sm",
                        style={"width": "50%"}
                    ),
                ], size="sm", style={"width": "100%", "marginBottom": "14px"}),

                html.Label("Sort", style={
                    "fontSize": "12px",
                    "color": ThemeColors.TEXT_PRIMARY,
                    "marginBottom": "4px",
                    "display": "block"
                }),
                dbc.ButtonGroup([
                    dbc.Button(
                        "Call $",
                        id="ms-btn-sort-call-imb",
                        color="secondary",
                        size="sm",
                        style={"width": "50%"}
                    ),
                    dbc.Button(
                        "Put $",
                        id="ms-btn-sort-put-imb",
                        color="secondary",
                        size="sm",
                        style={"width": "50%"}
                    ),
                ], size="sm", style={"width": "100%", "marginBottom": "8px"}),

                dbc.Button(
                    "Reset Ranks",
                    id="ms-btn-sort-rank",
                    color="primary",
                    size="sm",
                    style={"width": "100%"}
                ),
            ], className="panel", style={
                "width": "220px",
                "minWidth": "220px",
                "padding": "12px",
                "marginRight": "15px"
            }),

            # RIGHT CONTENT
            html.Div([
                html.Div([
                    # TABLE PANEL
                    html.Div([
                        html.H3("Rankings", style={
                            "textAlign": "center",
                            "color": ThemeColors.TEXT_PRIMARY,
                            "marginBottom": "10px",
                            "fontSize": "16px"
                        }),

                        dash_table.DataTable(
                            id="ms-table",
                            columns=[
                                {"name": "Ticker", "id": "symbol"},
                                {"name": "Expiry", "id": "expiration_date"},
                                {"name": "Type", "id": "structure"},
                                {
                                    "name": "Call $",
                                    "id": "total_call_prem",
                                    "type": "numeric",
                                    "format": MONEY_FMT
                                },
                                {
                                    "name": "Put $",
                                    "id": "total_put_prem",
                                    "type": "numeric",
                                    "format": MONEY_FMT
                                },
                                {
                                    "name": "Imbal %",
                                    "id": "imbalance_pct",
                                    "type": "numeric",
                                    "format": Format(scheme=Scheme.fixed, precision=1)
                                },
                                {"name": "Side", "id": "imbalance_side"},
                                {"name": "Rank", "id": "final_rank"},

                                # Hidden debug / helper columns
                                {"name": "DTE", "id": "days_to_expiry", "type": "numeric"},
                                {"name": "C:P", "id": "pairedness", "type": "numeric"},
                                {"name": "Score", "id": "score_for_rank", "type": "numeric"},
                                {"name": "Displace $", "id": "displacement_score", "type": "numeric"},
                                {"name": "% Diff", "id": "pct_diff", "type": "numeric"},
                                {"name": "Avg OI", "id": "avg_oi", "type": "numeric"},
                                {"name": "Call Imbal %", "id": "call_imbalance_pct", "type": "numeric"},
                                {"name": "Put Imbal %", "id": "put_imbalance_pct", "type": "numeric"},
                            ],
                            hidden_columns=[
                                "days_to_expiry",
                                "pairedness",
                                "score_for_rank",
                                "displacement_score",
                                "pct_diff",
                                "avg_oi",
                                "rank_numeric",
                                "call_imbalance_pct",
                                "put_imbalance_pct",
                            ],
                            data=[],
                            page_size=25,
                            sort_action="none",
                            style_table={**TABLE_STYLE_TABLE, "fontSize": "11px"},
                            style_cell={
                                **TABLE_STYLE_CELL,
                                "fontSize": "11px",
                                "padding": "4px 6px",
                                "textAlign": "center",
                                "height": "28px",
                                "lineHeight": "1.2",
                                "color": "#ffffff",
                                "backgroundColor": "transparent"
                            },
                            style_cell_conditional=[
                                {"if": {"column_id": "symbol"}, "width": "60px", "maxWidth": "60px"},
                                {"if": {"column_id": "expiration_date"}, "width": "85px", "maxWidth": "85px", "fontSize": "10px"},
                                {"if": {"column_id": "structure"}, "width": "65px", "maxWidth": "65px"},
                                {"if": {"column_id": "total_call_prem"}, "width": "90px", "maxWidth": "90px"},
                                {"if": {"column_id": "total_put_prem"}, "width": "90px", "maxWidth": "90px"},
                                {"if": {"column_id": "imbalance_pct"}, "width": "60px", "maxWidth": "60px"},
                                {"if": {"column_id": "imbalance_side"}, "width": "55px", "maxWidth": "55px", "fontSize": "10px"},
                                {"if": {"column_id": "final_rank"}, "width": "50px", "maxWidth": "50px", "fontSize": "10px"},
                            ],
                            style_header={
                                **TABLE_STYLE_HEADER,
                                "fontSize": "10px",
                                "padding": "4px 6px",
                                "height": "25px",
                                "fontWeight": "bold",
                                "color": "#ffffff"
                            },
                            style_data_conditional=[
                                {
                                    "if": {"state": "active"},
                                    "border": "1px solid #8A2BE2",
                                    "outline": "none",
                                    "backgroundColor": "transparent",
                                },
                                {
                                    "if": {"state": "selected"},
                                    "border": "1px solid #8A2BE2",
                                    "outline": "none",
                                    "backgroundColor": "transparent",
                                },
                                {
                                    "if": {"column_id": "structure"},
                                    "backgroundColor": "transparent",
                                    "color": "#ffffff"
                                },
                                {
                                    "if": {
                                        "filter_query": '{structure} = "BULLISH"',
                                        "column_id": "structure"
                                    },
                                    "backgroundColor": "#32a852",
                                    "color": "#ffffff",
                                    "fontWeight": "bold",
                                    "textAlign": "center",
                                },
                                {
                                    "if": {
                                        "filter_query": '{structure} = "BEARISH"',
                                        "column_id": "structure"
                                    },
                                    "backgroundColor": "#de3557",
                                    "color": "#ffffff",
                                    "fontWeight": "bold",
                                    "textAlign": "center",
                                },
                                {
                                    "if": {
                                        "filter_query": '{imbalance_pct} >= 80',
                                        "column_id": "imbalance_pct"
                                    },
                                    "color": "#FFD700",
                                    "fontWeight": "bold",
                                },
                                {
                                    "if": {
                                        "filter_query": '{imbalance_side} = "CALL"',
                                        "column_id": "imbalance_side"
                                    },
                                    "color": "#7CFC98",
                                    "fontWeight": "bold",
                                },
                                {
                                    "if": {
                                        "filter_query": '{imbalance_side} = "PUT"',
                                        "column_id": "imbalance_side"
                                    },
                                    "color": "#FF8DA1",
                                    "fontWeight": "bold",
                                },
                            ]
                        )
                    ], className="panel", style={"flex": "1", "paddingRight": "15px"}),

                    # PREVIEW PANEL
                    html.Div([
                        html.H3("Preview", style={
                            "textAlign": "center",
                            "color": ThemeColors.TEXT_PRIMARY,
                            "marginBottom": "10px",
                            "fontSize": "16px"
                        }),
                        dcc.Graph(
                            id="ms-preview-graph",
                            figure=placeholder_fig("Select a ticker on the left"),
                            config={"displayModeBar": False}
                        )
                    ], className="panel", style={"flex": "1", "paddingLeft": "15px"})
                ], style={
                    "display": "flex",
                    "flexDirection": "row",
                    "alignItems": "flex-start"
                })
            ], style={"flex": "1"})
        ], style={"display": "flex", "alignItems": "flex-start"})
    ])
], style={"padding": "15px"})


# ══════════════════════════════════════════════════════════════════════════════
# CALLBACKS
# ══════════════════════════════════════════════════════════════════════════════

@dash.callback(
    Output("ms-month-dropdown", "options"),
    Input("ms-search", "value"),
)
def populate_month_dropdown(search_value: str) -> list:
    df = load_market_structure()

    if not df.empty:
        df = df[df["rank_numeric"] <= 100].copy()

    return get_month_options(df, search_value or "")


@dash.callback(
    Output("ms-sort-mode", "data"),
    Input("ms-btn-sort-call-imb", "n_clicks"),
    Input("ms-btn-sort-put-imb", "n_clicks"),
    Input("ms-btn-sort-rank", "n_clicks"),
    prevent_initial_call=True
)
def set_sort_mode(call_clicks, put_clicks, rank_clicks):
    ctx = dash.callback_context
    if not ctx.triggered:
        return "rank"

    button_id = ctx.triggered[0]["prop_id"].split(".")[0]

    if button_id == "ms-btn-sort-call-imb":
        return "call_imbalance"
    if button_id == "ms-btn-sort-put-imb":
        return "put_imbalance"
    return "rank"


@dash.callback(
    Output("ms-btn-sort-call-imb", "color"),
    Output("ms-btn-sort-put-imb", "color"),
    Output("ms-btn-sort-rank", "color"),
    Input("ms-sort-mode", "data"),
)
def update_sort_button_colors(sort_mode):
    return (
        "primary" if sort_mode == "call_imbalance" else "secondary",
        "primary" if sort_mode == "put_imbalance" else "secondary",
        "primary" if sort_mode == "rank" else "secondary",
    )


@dash.callback(
    Output("ms-table", "data"),
    Input("ms-search", "value"),
    Input("ms-month-dropdown", "value"),
    Input("ms-sort-mode", "data"),
)
def update_ms_data(search_value: str, selected_month: str, sort_mode: str) -> list:
    df = load_market_structure()

    # Only keep the original top 100 ranks
    if not df.empty:
        df = df[df["rank_numeric"] <= 100].copy()

    df = filter_data(df, search_value or "", selected_month or "")

    if df.empty:
        return []

    if sort_mode == "call_imbalance":
        df = df.sort_values(
            by=["call_imbalance_pct", "imbalance_pct", "rank_numeric"],
            ascending=[False, False, True]
        )
    elif sort_mode == "put_imbalance":
        df = df.sort_values(
            by=["put_imbalance_pct", "imbalance_pct", "rank_numeric"],
            ascending=[False, False, True]
        )
    else:
        df = df.sort_values("rank_numeric", ascending=True)

    return df.to_dict("records")


# UPDATED CALLBACK - Now handles view mode toggle
@dash.callback(
    [Output("ms-preview-graph", "figure"),
     Output("ms-btn-oi-view", "color"),
     Output("ms-btn-premium-view", "color")],
    [Input("ms-table", "active_cell"),
     Input("ms-btn-oi-view", "n_clicks"),
     Input("ms-btn-premium-view", "n_clicks")],
    [State("ms-table", "data"),
     State("ms-table", "page_current"),
     State("ms-table", "page_size")],
    prevent_initial_call=True
)
def update_preview(active_cell, oi_clicks, premium_clicks, rows, page_current, page_size):
    """
    Update preview graph based on selected table row and view mode.
    Defaults to Premium view.
    """
    # Determine view mode from button clicks
    ctx = dash.callback_context
    view_mode = 'premium'  # Default to premium view

    if ctx.triggered:
        button_id = ctx.triggered[0]['prop_id'].split('.')[0]
        if button_id == 'ms-btn-oi-view':
            view_mode = 'oi'
        elif button_id == 'ms-btn-premium-view':
            view_mode = 'premium'

    # Set button colors based on active view
    oi_color = 'primary' if view_mode == 'oi' else 'secondary'
    premium_color = 'primary' if view_mode == 'premium' else 'secondary'

    # Check if we have a valid selection
    if not active_cell or not rows:
        return placeholder_fig("Select a ticker on the left"), oi_color, premium_color

    page_current = page_current or 0
    page_size    = page_size    or 25
    abs_idx      = page_current * page_size + active_cell.get("row", 0)

    if abs_idx < 0 or abs_idx >= len(rows):
        return placeholder_fig("Select a ticker on the left"), oi_color, premium_color

    row_data            = rows[abs_idx]
    symbol              = row_data.get("symbol")
    expiration_date     = row_data.get("expiration_date")
    highlight_structure = (row_data.get("structure") or "").strip().upper()

    if not symbol:
        return placeholder_fig("Select a ticker on the left"), oi_color, premium_color

    try:
        fig = make_option_chain_figure(
            symbol=symbol,
            show_unusual=True,
            highlight_expiry=expiration_date,
            highlight_structure=highlight_structure,
            view_mode=view_mode,  # Now dynamic based on button clicks
        )
        fig.update_layout(uirevision=None, autosize=True)
        fig.update_xaxes(autorange=True)
        fig.update_yaxes(autorange=True)
        fig.update_layout(yaxis2=dict(autorange=True))
        return fig, oi_color, premium_color
    except Exception as e:
        logger.error(f"Failed to generate preview for {symbol}: {e}")
        return placeholder_fig(f"Error loading {symbol}"), oi_color, premium_color