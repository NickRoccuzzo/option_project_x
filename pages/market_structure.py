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
    # Lowered from 15k — premium ranking already filters noise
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

    # ── Numeric safety ────────────────────────────────────────────────────
    prem_cols = [
        "call_premium_OI",     "call_premium_OI_2nd",  "call_premium_OI_3rd",
        "put_premium_OI",      "put_premium_OI_2nd",   "put_premium_OI_3rd",
    ]
    strike_cols = [
        "call_strike_OI",      "call_strike_OI_2nd",   "call_strike_OI_3rd",
        "put_strike_OI",       "put_strike_OI_2nd",    "put_strike_OI_3rd",
    ]
    for c in prem_cols + strike_cols:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0)

    spot = pd.to_numeric(df["spot_price"], errors="coerce").replace(0, np.nan)

    # ── Signal 1: Displacement score ──────────────────────────────────────
    # (strike / spot − 1) × premium  for each of the 6 top-OI contracts.
    # Positive term = that contract's strike sits above spot.
    # Summing all six: a stock where even the largest puts are above spot
    # (VKTX / NTNX pattern) produces a strongly positive total.
    def displacement(strike_col, prem_col):
        return ((df[strike_col] / spot) - 1.0) * df[prem_col]

    displacement_score = (
        displacement("call_strike_OI",     "call_premium_OI")
        + displacement("call_strike_OI_2nd", "call_premium_OI_2nd")
        + displacement("call_strike_OI_3rd", "call_premium_OI_3rd")
        + displacement("put_strike_OI",      "put_premium_OI")
        + displacement("put_strike_OI_2nd",  "put_premium_OI_2nd")
        + displacement("put_strike_OI_3rd",  "put_premium_OI_3rd")
    ).fillna(0.0)

    # Direction → structure
    df["structure"] = np.where(displacement_score >= 0, "BULLISH", "BEARISH")

    # ── Signal 2: Side imbalance ──────────────────────────────────────────
    # How extreme is the call vs put premium split?
    # 0 = perfectly balanced, 1 = entirely one-sided (UUUU: ~0.986)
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

    # ── Ranking ───────────────────────────────────────────────────────────
    # All multipliers are percentile-ranked so no single factor can dominate
    # due to raw magnitude differences between large-cap and small-cap names.

    disp_abs_rank  = displacement_score.abs().rank(pct=True).fillna(0.0)
    imbalance_rank = imbalance.rank(pct=True).fillna(0.0)
    total_prem_rank = total_prem.rank(pct=True).fillna(0.0)
    dte_rank       = df["days_to_expiry"].rank(pct=True).fillna(0.0)

    imbalance_boost   = 1.0 + 0.80 * imbalance_rank   # up to +80%
    total_prem_boost  = 1.0 + 0.40 * total_prem_rank  # up to +40%
    dte_factor        = 1.0 + 0.30 * dte_rank          # up to +30%

    # Primary driver is the abs displacement (how far + how much premium).
    # Imbalance boost elevates the UUUU one-sided extreme.
    # Total prem boost elevates large absolute positioning.
    # DTE factor rewards longer-dated conviction.
    score_for_rank = (
        displacement_score.abs()
        * imbalance_boost
        * total_prem_boost
        * dte_factor
    )

    total_n = len(df)
    if total_n > 0:
        ranks = score_for_rank.rank(ascending=False, method="dense").astype(int)
        df["rank_numeric"] = ranks
        df["final_rank"] = ranks.astype(str) + f"/{total_n}"
    else:
        df["rank_numeric"] = 0
        df["final_rank"] = ""

    # ── Expose derived columns for table ─────────────────────────────────
    df["total_call_prem"] = total_call_prem.round(0).astype(int)
    df["total_put_prem"]  = total_put_prem.round(0).astype(int)
    df["imbalance_pct"]   = (imbalance * 100).round(1)

    # Debug (hidden)
    df["score_for_rank"]      = score_for_rank.round(2)
    df["displacement_score"]  = displacement_score.round(0)

    df = df.sort_values("rank_numeric")
    df = df.drop(columns=["call_OI_sum", "put_OI_sum"], errors="ignore")
    return df


def get_month_options(df: pd.DataFrame, search_term: str = "") -> list:
    if df.empty:
        return []
    if search_term:
        term = search_term.strip().upper()
        df = df[df["symbol"].str.upper().str.contains(term, na=False)]
    df = df.copy()
    df["expiry_month"] = df["expiration_date"].str[:7]
    months = sorted(df["expiry_month"].dropna().unique())
    return [
        {
            "label": f"{format_month_display(m)} ({len(df[df['expiry_month'] == m])})",
            "value": m
        }
        for m in months
    ]


def filter_data(df: pd.DataFrame, search_term: str = "", selected_month: str = "") -> pd.DataFrame:
    if df.empty:
        return df
    if search_term:
        term = search_term.strip().upper()
        df = df[df["symbol"].str.upper().str.contains(term, na=False)]
    if selected_month:
        df = df.copy()
        df["expiry_month"] = df["expiration_date"].str[:7]
        df = df[df["expiry_month"] == selected_month].drop(columns=["expiry_month"], errors="ignore")
    return df.sort_values("rank_numeric")


layout = html.Div([
    html.Div([
        html.P(
            "Ranked by premium displacement (how far above/below spot the top strikes sit, "
            "weighted by premium) × imbalance (how one-sided call vs put premium is) × "
            "total premium × DTE.",
            style={
                "fontSize": "11px",
                "fontStyle": "italic",
                "marginBottom": "10px",
                "color": ThemeColors.TEXT_PRIMARY,
                "textAlign": "center",
                "padding": "6px 10px",
                "backgroundColor": "rgba(138, 43, 226, 0.08)",
                "borderRadius": "4px",
                "border": "1px solid rgba(138, 43, 226, 0.18)"
            }
        ),

        html.Div([
            # ── Left panel: filters + table ───────────────────────────────
            html.Div([
                html.Div([
                    # Month filter
                    html.Div([
                        html.Span("Month:", style={
                            "fontSize": "11px", "fontWeight": "bold",
                            "color": "white", "marginRight": "6px", "lineHeight": "28px"
                        }),
                        dcc.Dropdown(
                            id="ms-month-dropdown",
                            options=[], value=None, placeholder="All Months",
                            clearable=True,
                            style={"width": "140px", "fontSize": "11px", "minHeight": "28px"},
                            className="compact-dropdown"
                        )
                    ], style={"display": "flex", "alignItems": "center", "marginRight": "15px"}),

                    # Search
                    html.Div([
                        html.Span("Search:", style={
                            "fontSize": "11px", "fontWeight": "bold",
                            "color": "white", "marginRight": "6px", "lineHeight": "28px"
                        }),
                        dcc.Input(
                            id="ms-search", type="text", value="",
                            placeholder="Ticker...", debounce=True,
                            style={
                                "width": "120px", "padding": "4px 8px",
                                "borderRadius": "4px", "border": "1px solid #495057",
                                "backgroundColor": "#495057", "color": "white",
                                "fontSize": "11px", "height": "28px"
                            }
                        )
                    ], style={"display": "flex", "alignItems": "center"})
                ], style={
                    "display": "flex", "alignItems": "center",
                    "backgroundColor": "#343a40", "padding": "8px 12px",
                    "borderRadius": "4px", "marginBottom": "10px",
                    "border": "1px solid #495057"
                }),

                dash_table.DataTable(
                    id="ms-table",
                    columns=[
                        {"name": "Ticker",   "id": "symbol"},
                        {"name": "Expiry",   "id": "expiration_date"},
                        {"name": "Type",     "id": "structure"},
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
                        {"name": "Rank", "id": "final_rank"},

                        # Hidden debug
                        {"name": "DTE",         "id": "days_to_expiry",     "type": "numeric"},
                        {"name": "C:P",         "id": "pairedness",         "type": "numeric"},
                        {"name": "Score",       "id": "score_for_rank",     "type": "numeric"},
                        {"name": "Displace $",  "id": "displacement_score", "type": "numeric"},
                        {"name": "% Diff",      "id": "pct_diff",           "type": "numeric"},
                        {"name": "Avg OI",      "id": "avg_oi",             "type": "numeric"},
                    ],
                    hidden_columns=[
                        "days_to_expiry", "pairedness", "score_for_rank",
                        "displacement_score", "pct_diff", "avg_oi", "rank_numeric"
                    ],
                    data=[],
                    page_size=25,
                    sort_action="native",
                    style_table={**TABLE_STYLE_TABLE, "fontSize": "11px"},
                    style_cell={
                        **TABLE_STYLE_CELL,
                        "fontSize": "11px", "padding": "4px 6px",
                        "textAlign": "center", "height": "28px",
                        "lineHeight": "1.2", "color": "#ffffff",
                        "backgroundColor": "transparent"
                    },
                    style_cell_conditional=[
                        {"if": {"column_id": "symbol"},          "width": "60px",  "maxWidth": "60px"},
                        {"if": {"column_id": "expiration_date"}, "width": "85px",  "maxWidth": "85px", "fontSize": "10px"},
                        {"if": {"column_id": "structure"},       "width": "65px",  "maxWidth": "65px"},
                        {"if": {"column_id": "total_call_prem"}, "width": "90px",  "maxWidth": "90px"},
                        {"if": {"column_id": "total_put_prem"},  "width": "90px",  "maxWidth": "90px"},
                        {"if": {"column_id": "imbalance_pct"},   "width": "60px",  "maxWidth": "60px"},
                        {"if": {"column_id": "final_rank"},      "width": "50px",  "maxWidth": "50px", "fontSize": "10px"},
                    ],
                    style_header={
                        **TABLE_STYLE_HEADER,
                        "fontSize": "10px", "padding": "4px 6px",
                        "height": "25px", "fontWeight": "bold", "color": "#ffffff"
                    },
                    style_data_conditional=[
                        {
                            "if": {"state": "active"},
                            "border": "1px solid #8A2BE2", "outline": "none",
                            "backgroundColor": "transparent",
                        },
                        {
                            "if": {"state": "selected"},
                            "border": "1px solid #8A2BE2", "outline": "none",
                            "backgroundColor": "transparent",
                        },
                        {
                            "if": {"column_id": "structure"},
                            "backgroundColor": "transparent", "color": "#ffffff"
                        },
                        {
                            "if": {
                                "filter_query": '{structure} = "BULLISH"',
                                "column_id": "structure"
                            },
                            "backgroundColor": "#32a852", "color": "#ffffff",
                            "fontWeight": "bold", "textAlign": "center",
                        },
                        {
                            "if": {
                                "filter_query": '{structure} = "BEARISH"',
                                "column_id": "structure"
                            },
                            "backgroundColor": "#de3557", "color": "#ffffff",
                            "fontWeight": "bold", "textAlign": "center",
                        },
                        # Highlight high imbalance rows (≥ 80%)
                        {
                            "if": {
                                "filter_query": "{imbalance_pct} >= 80",
                                "column_id": "imbalance_pct"
                            },
                            "color": "#FFD700", "fontWeight": "bold",
                        },
                    ]
                )
            ], className="panel", style={"flex": "1", "paddingRight": "15px"}),

            # ── Right panel: preview ──────────────────────────────────────
            html.Div([
                html.H3("Preview", style={
                    "textAlign": "center", "color": ThemeColors.TEXT_PRIMARY,
                    "marginBottom": "10px", "fontSize": "16px"
                }),
                dcc.Graph(
                    id="ms-preview-graph",
                    figure=placeholder_fig("Select a ticker on the left"),
                    config={"displayModeBar": False}
                )
            ], className="panel", style={"flex": "1", "paddingLeft": "15px"})
        ], style={
            "display": "flex", "flexDirection": "row",
            "alignItems": "flex-start", "marginTop": "15px"
        }),
    ])
], style={"padding": "15px"})


@dash.callback(
    Output("ms-month-dropdown", "options"),
    Input("ms-search", "value"),
)
def populate_month_dropdown(search_value: str) -> list:
    df = load_market_structure()
    return get_month_options(df, search_value or "")


@dash.callback(
    Output("ms-table", "data"),
    Input("ms-search", "value"),
    Input("ms-month-dropdown", "value"),
)
def update_ms_data(search_value: str, selected_month: str) -> list:
    df = load_market_structure()
    df = filter_data(df, search_value or "", selected_month or "")
    return df.to_dict("records")


@dash.callback(
    Output("ms-preview-graph", "figure"),
    Input("ms-table", "active_cell"),
    Input("ms-table", "data"),
    State("ms-table", "page_current"),
    State("ms-table", "page_size"),
    prevent_initial_call=True
)
def update_preview(active_cell: dict, rows: list, page_current: int, page_size: int):
    if not active_cell or not rows:
        return placeholder_fig("Select a ticker on the left")

    page_current = page_current or 0
    page_size    = page_size    or 25
    abs_idx      = page_current * page_size + active_cell.get("row", 0)

    if abs_idx < 0 or abs_idx >= len(rows):
        return placeholder_fig("Select a ticker on the left")

    row_data            = rows[abs_idx]
    symbol              = row_data.get("symbol")
    expiration_date     = row_data.get("expiration_date")
    highlight_structure = (row_data.get("structure") or "").strip().upper()

    if not symbol:
        return placeholder_fig("Select a ticker on the left")

    try:
        fig = make_option_chain_figure(
            symbol=symbol,
            show_unusual=True,
            highlight_expiry=expiration_date,
            highlight_structure=highlight_structure,
            view_mode="premium",
        )
        fig.update_layout(uirevision=None, autosize=True)
        fig.update_xaxes(autorange=True)
        fig.update_yaxes(autorange=True)
        fig.update_layout(yaxis2=dict(autorange=True))
        return fig
    except Exception as e:
        logger.error(f"Failed to generate preview for {symbol}: {e}")
        return placeholder_fig(f"Error loading {symbol}")