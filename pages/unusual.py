import dash
import logging
import sqlite3
import pandas as pd
import numpy as np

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
    ThemeColors
)

dash.register_page(__name__, path='/unusual', name='Unusual Volume')

logger = logging.getLogger(__name__)

MONEY_FMT = Format(
    symbol=Symbol.yes,
    symbol_prefix='$',
    group=Group.yes,
    group_delimiter=',',
    scheme=Scheme.fixed,
    precision=0
)


def get_unusual_report() -> pd.DataFrame:
    """
    Returns a ranked unusual-options view with one row per (ticker, expiration_date).

    Ranking philosophy:
    - Reward unusual flow that dominates the ticker's own chain context
    - Reward OTM call pressure above spot (bullish) and OTM put pressure below spot (bearish)
    - Keep raw size as only a mild confirmer rather than the main driver

    Notes:
    - Uses option_chain summary fields as chain context.
    - If your DB later stores exact unusual strike rows, that would be even better.
    """
    try:
        db_path = get_latest_db()
    except FileNotFoundError as e:
        logger.warning(str(e) if hasattr(e, "__str__") else "No DB found")
        return pd.DataFrame()

    try:
        conn = sqlite3.connect(str(db_path))
        df = pd.read_sql_query(
            """
            SELECT
                u.ticker,
                u.expiration_date,
                u.side,
                u.total_spent,

                oc.spot_price,

                -- Chain premium context
                oc.call_premium_OI,
                oc.call_premium_OI_2nd,
                oc.call_premium_OI_3rd,
                oc.put_premium_OI,
                oc.put_premium_OI_2nd,
                oc.put_premium_OI_3rd,

                -- Chain strike context
                oc.call_strike_OI,
                oc.call_strike_OI_2nd,
                oc.call_strike_OI_3rd,
                oc.put_strike_OI,
                oc.put_strike_OI_2nd,
                oc.put_strike_OI_3rd,

                -- OTM pressure context
                oc.otm_call_premium_total,
                oc.otm_put_premium_total

            FROM unusual_volume_report u
            LEFT JOIN option_chain oc
              ON u.ticker = oc.ticker
             AND u.expiration_date = oc.expiration_date
            """,
            conn
        )
        conn.close()
    except Exception as e:
        logger.error(f"Failed loading unusual report data: {e}")
        return pd.DataFrame()

    if df.empty:
        return df

    # ── Normalize types ───────────────────────────────────────────────────
    df["expiration_date"] = pd.to_datetime(df["expiration_date"], errors="coerce")
    df["side"] = df["side"].astype(str).str.strip().str.lower()
    df["total_spent"] = pd.to_numeric(df["total_spent"], errors="coerce").fillna(0.0)
    df["spot_price"] = pd.to_numeric(df["spot_price"], errors="coerce")

    chain_cols = [
        "call_premium_OI", "call_premium_OI_2nd", "call_premium_OI_3rd",
        "put_premium_OI", "put_premium_OI_2nd", "put_premium_OI_3rd",
    ]
    for c in chain_cols:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0)

    strike_cols = [
        "call_strike_OI", "call_strike_OI_2nd", "call_strike_OI_3rd",
        "put_strike_OI", "put_strike_OI_2nd", "put_strike_OI_3rd",
    ]
    for c in strike_cols:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0)

    otm_cols = [
        "otm_call_premium_total",
        "otm_put_premium_total",
    ]
    for c in otm_cols:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0)

    # ── DTE (business days to expiry) ─────────────────────────────────────
    today = np.datetime64(pd.Timestamp.today().normalize(), "D")
    df["DTE"] = np.busday_count(
        today,
        df["expiration_date"].values.astype("datetime64[D]")
    )

    # ── Pivot unusual flow: one row per ticker+expiry ─────────────────────
    call_df = (
        df[df["side"] == "call"]
        .groupby(["ticker", "expiration_date"], as_index=False)
        .agg(
            call_spent=("total_spent", "sum"),
            spot_price=("spot_price", "max"),
            DTE=("DTE", "min"),

            call_premium_OI=("call_premium_OI", "max"),
            call_premium_OI_2nd=("call_premium_OI_2nd", "max"),
            call_premium_OI_3rd=("call_premium_OI_3rd", "max"),
            put_premium_OI=("put_premium_OI", "max"),
            put_premium_OI_2nd=("put_premium_OI_2nd", "max"),
            put_premium_OI_3rd=("put_premium_OI_3rd", "max"),

            call_strike_OI=("call_strike_OI", "max"),
            call_strike_OI_2nd=("call_strike_OI_2nd", "max"),
            call_strike_OI_3rd=("call_strike_OI_3rd", "max"),
            put_strike_OI=("put_strike_OI", "max"),
            put_strike_OI_2nd=("put_strike_OI_2nd", "max"),
            put_strike_OI_3rd=("put_strike_OI_3rd", "max"),

            otm_call_premium_total=("otm_call_premium_total", "max"),
            otm_put_premium_total=("otm_put_premium_total", "max"),
        )
    )

    put_df = (
        df[df["side"] == "put"]
        .groupby(["ticker", "expiration_date"], as_index=False)
        .agg(
            put_spent=("total_spent", "sum"),
            spot_price=("spot_price", "max"),
            DTE=("DTE", "min"),

            call_premium_OI=("call_premium_OI", "max"),
            call_premium_OI_2nd=("call_premium_OI_2nd", "max"),
            call_premium_OI_3rd=("call_premium_OI_3rd", "max"),
            put_premium_OI=("put_premium_OI", "max"),
            put_premium_OI_2nd=("put_premium_OI_2nd", "max"),
            put_premium_OI_3rd=("put_premium_OI_3rd", "max"),

            call_strike_OI=("call_strike_OI", "max"),
            call_strike_OI_2nd=("call_strike_OI_2nd", "max"),
            call_strike_OI_3rd=("call_strike_OI_3rd", "max"),
            put_strike_OI=("put_strike_OI", "max"),
            put_strike_OI_2nd=("put_strike_OI_2nd", "max"),
            put_strike_OI_3rd=("put_strike_OI_3rd", "max"),

            otm_call_premium_total=("otm_call_premium_total", "max"),
            otm_put_premium_total=("otm_put_premium_total", "max"),
        )
    )

    g = pd.merge(
        call_df,
        put_df,
        on=["ticker", "expiration_date"],
        how="outer",
        suffixes=("", "_putside")
    )

    # ── Fill / carry values across sides ──────────────────────────────────
    g["call_spent"] = g["call_spent"].fillna(0.0)
    g["put_spent"] = g["put_spent"].fillna(0.0)

    if "spot_price" not in g.columns:
        g["spot_price"] = np.nan
    if "DTE" not in g.columns:
        g["DTE"] = 0

    if "spot_price_putside" in g.columns:
        g["spot_price"] = g["spot_price"].fillna(g["spot_price_putside"])
    if "DTE_putside" in g.columns:
        g["DTE"] = g["DTE"].fillna(g["DTE_putside"])

    chain_pairs = [
        ("call_premium_OI", "call_premium_OI_putside"),
        ("call_premium_OI_2nd", "call_premium_OI_2nd_putside"),
        ("call_premium_OI_3rd", "call_premium_OI_3rd_putside"),
        ("put_premium_OI", "put_premium_OI_putside"),
        ("put_premium_OI_2nd", "put_premium_OI_2nd_putside"),
        ("put_premium_OI_3rd", "put_premium_OI_3rd_putside"),
    ]
    for base_col, alt_col in chain_pairs:
        if base_col not in g.columns:
            g[base_col] = 0.0
        g[base_col] = pd.to_numeric(g[base_col], errors="coerce").fillna(0.0)
        if alt_col in g.columns:
            g[alt_col] = pd.to_numeric(g[alt_col], errors="coerce").fillna(0.0)
            g[base_col] = g[base_col].where(g[base_col] != 0, g[alt_col])

    strike_pairs = [
        ("call_strike_OI", "call_strike_OI_putside"),
        ("call_strike_OI_2nd", "call_strike_OI_2nd_putside"),
        ("call_strike_OI_3rd", "call_strike_OI_3rd_putside"),
        ("put_strike_OI", "put_strike_OI_putside"),
        ("put_strike_OI_2nd", "put_strike_OI_2nd_putside"),
        ("put_strike_OI_3rd", "put_strike_OI_3rd_putside"),
    ]
    for base_col, alt_col in strike_pairs:
        if base_col not in g.columns:
            g[base_col] = 0.0
        g[base_col] = pd.to_numeric(g[base_col], errors="coerce").fillna(0.0)
        if alt_col in g.columns:
            g[alt_col] = pd.to_numeric(g[alt_col], errors="coerce").fillna(0.0)
            g[base_col] = g[base_col].where(g[base_col] != 0, g[alt_col])

    otm_pairs = [
        ("otm_call_premium_total", "otm_call_premium_total_putside"),
        ("otm_put_premium_total", "otm_put_premium_total_putside"),
    ]
    for base_col, alt_col in otm_pairs:
        if base_col not in g.columns:
            g[base_col] = 0.0
        g[base_col] = pd.to_numeric(g[base_col], errors="coerce").fillna(0.0)
        if alt_col in g.columns:
            g[alt_col] = pd.to_numeric(g[alt_col], errors="coerce").fillna(0.0)
            g[base_col] = g[base_col].where(g[base_col] != 0, g[alt_col])

    # ── Build chain context totals ────────────────────────────────────────
    g["total_chain_call_prem"] = (
        g["call_premium_OI"] +
        g["call_premium_OI_2nd"] +
        g["call_premium_OI_3rd"]
    )

    g["total_chain_put_prem"] = (
        g["put_premium_OI"] +
        g["put_premium_OI_2nd"] +
        g["put_premium_OI_3rd"]
    )

    g["total_chain_prem"] = g["total_chain_call_prem"] + g["total_chain_put_prem"]

    g["total_spent"] = g["call_spent"] + g["put_spent"]
    g = g[g["total_spent"] > 0].copy()

    if g.empty:
        return g

    # ── Relative dominance metrics ────────────────────────────────────────
    g["call_share_of_call_chain"] = (
        g["call_spent"] / g["total_chain_call_prem"].replace(0, np.nan)
    ).fillna(0.0)

    g["put_share_of_put_chain"] = (
        g["put_spent"] / g["total_chain_put_prem"].replace(0, np.nan)
    ).fillna(0.0)

    g["call_share_of_total_chain"] = (
        g["call_spent"] / g["total_chain_prem"].replace(0, np.nan)
    ).fillna(0.0)

    g["put_share_of_total_chain"] = (
        g["put_spent"] / g["total_chain_prem"].replace(0, np.nan)
    ).fillna(0.0)

    g["flow_side"] = np.where(
        g["call_spent"] > g["put_spent"],
        "CALL",
        np.where(g["put_spent"] > g["call_spent"], "PUT", "BAL")
    )

    g["dominance_score"] = (
        g[["call_share_of_call_chain", "put_share_of_put_chain"]].max(axis=1) * 0.65
        +
        g[["call_share_of_total_chain", "put_share_of_total_chain"]].max(axis=1) * 0.35
    )

    # ── Directional structure from weighted strikes vs spot ───────────────
    spot = g["spot_price"].replace(0, np.nan)

    g["call_weighted_strike"] = (
        (
            g["call_strike_OI"] * g["call_premium_OI"] +
            g["call_strike_OI_2nd"] * g["call_premium_OI_2nd"] +
            g["call_strike_OI_3rd"] * g["call_premium_OI_3rd"]
        ) / g["total_chain_call_prem"].replace(0, np.nan)
    ).fillna(0.0)

    g["put_weighted_strike"] = (
        (
            g["put_strike_OI"] * g["put_premium_OI"] +
            g["put_strike_OI_2nd"] * g["put_premium_OI_2nd"] +
            g["put_strike_OI_3rd"] * g["put_premium_OI_3rd"]
        ) / g["total_chain_put_prem"].replace(0, np.nan)
    ).fillna(0.0)

    call_direction_component = (
        ((g["call_weighted_strike"] / spot) - 1.0) * g["call_spent"]
    ).fillna(0.0)

    put_direction_component = (
        ((g["put_weighted_strike"] / spot) - 1.0) * g["put_spent"]
    ).fillna(0.0)

    g["directional_score"] = call_direction_component + put_direction_component

    # ── OTM bullish / bearish pressure ────────────────────────────────────
    g["otm_call_share"] = (
        g["otm_call_premium_total"] / g["total_chain_prem"].replace(0, np.nan)
    ).fillna(0.0)

    g["otm_put_share"] = (
        g["otm_put_premium_total"] / g["total_chain_prem"].replace(0, np.nan)
    ).fillna(0.0)

    g["call_above_spot_pct"] = np.maximum(
        (g["call_weighted_strike"] / spot) - 1.0,
        0.0
    ).fillna(0.0)

    g["put_below_spot_pct"] = np.maximum(
        1.0 - (g["put_weighted_strike"] / spot),
        0.0
    ).fillna(0.0)

    g["bullish_pressure"] = (
        g["otm_call_share"] *
        (1.0 + g["call_above_spot_pct"]) *
        (1.0 + g["call_share_of_call_chain"])
    )

    g["bearish_pressure"] = (
        g["otm_put_share"] *
        (1.0 + g["put_below_spot_pct"]) *
        (1.0 + g["put_share_of_put_chain"])
    )

    g["structure"] = np.where(
        g["bullish_pressure"] >= g["bearish_pressure"],
        "BULLISH",
        "BEARISH"
    )

    # ── Mild secondary boosters only ──────────────────────────────────────
    dte_pct = g["DTE"].rank(pct=True).fillna(0.0)
    dte_factor = 1.0 + 0.20 * dte_pct

    spot_pct = g["spot_price"].rank(pct=True).fillna(0.5)
    spot_factor = 1.0 + 0.15 * (1.0 - spot_pct)

    spent_pct = g["total_spent"].rank(pct=True).fillna(0.0)
    spent_factor = 1.0 + 0.20 * spent_pct

    direction_strength = g["directional_score"].abs().rank(pct=True).fillna(0.0)
    direction_factor = 1.0 + 0.25 * direction_strength

    bullish_rank = g["bullish_pressure"].rank(pct=True).fillna(0.0)
    bearish_rank = g["bearish_pressure"].rank(pct=True).fillna(0.0)
    pressure_factor = 1.0 + 1.25 * np.maximum(bullish_rank, bearish_rank)

    g["rank_score"] = (
        g["dominance_score"] *
        dte_factor *
        spot_factor *
        spent_factor *
        direction_factor *
        pressure_factor
    )

    # Hidden/debug columns
    g["dte_factor"] = dte_factor.round(3)
    g["spot_factor"] = spot_factor.round(3)
    g["spent_factor"] = spent_factor.round(3)
    g["direction_factor"] = direction_factor.round(3)
    g["pressure_factor"] = pressure_factor.round(3)

    # Sort strongest first
    g = g.sort_values(
        ["rank_score", "bullish_pressure", "bearish_pressure", "dominance_score", "total_spent"],
        ascending=[False, False, False, False, False]
    ).reset_index(drop=True)

    # Format expiry after date math
    g["expiration_date"] = g["expiration_date"].dt.strftime("%Y-%m-%d")

    return g


def layout():
    return html.Div([
        html.P(
            "* Ranked by dominance within each ticker's own option chain, with extra weight for strong OTM bullish or bearish pressure. "
            "Calls well above spot boost bullish names, while puts well below spot boost bearish names.",
            style={
                "fontSize": "11px",
                "fontStyle": "italic",
                "marginBottom": "8px",
                "color": ThemeColors.TEXT_PRIMARY
            }
        ),

        html.Div([
            # ── Left panel: search + table ──────────────────────────────
            html.Div([
                dcc.Input(
                    id='ticker-search',
                    type='text',
                    value='',
                    placeholder='Filter by ticker',
                    style={'marginBottom': '10px', 'width': '250px'}
                ),

                dash_table.DataTable(
                    id='unusual-table',
                    columns=[
                        {'name': 'Ticker', 'id': 'ticker'},
                        {'name': 'Expiry', 'id': 'expiration_date'},
                        {'name': 'Structure', 'id': 'structure'},
                        {
                            'name': 'Spot',
                            'id': 'spot_price',
                            'type': 'numeric',
                            'format': Format(scheme=Scheme.fixed, precision=2)
                        },
                        {
                            'name': 'Call $',
                            'id': 'call_spent',
                            'type': 'numeric',
                            'format': MONEY_FMT
                        },
                        {
                            'name': 'Put $',
                            'id': 'put_spent',
                            'type': 'numeric',
                            'format': MONEY_FMT
                        },
                        {
                            'name': 'Total $',
                            'id': 'total_spent',
                            'type': 'numeric',
                            'format': MONEY_FMT
                        },
                        {
                            'name': 'Flow Side',
                            'id': 'flow_side'
                        },
                        {
                            'name': 'Dom %',
                            'id': 'dominance_score',
                            'type': 'numeric',
                            'format': Format(scheme=Scheme.percentage, precision=1)
                        },
                        {
                            'name': 'Bull %',
                            'id': 'bullish_pressure',
                            'type': 'numeric',
                            'format': Format(scheme=Scheme.percentage, precision=1)
                        },
                        {
                            'name': 'Bear %',
                            'id': 'bearish_pressure',
                            'type': 'numeric',
                            'format': Format(scheme=Scheme.percentage, precision=1)
                        },
                        {
                            'name': 'Rank Score',
                            'id': 'rank_score',
                            'type': 'numeric',
                            'format': Format(scheme=Scheme.fixed, precision=3)
                        },

                        # Hidden/debug
                        {'name': 'DTE', 'id': 'DTE', 'type': 'numeric'},
                        {'name': 'DTE x', 'id': 'dte_factor', 'type': 'numeric'},
                        {'name': 'Spot x', 'id': 'spot_factor', 'type': 'numeric'},
                        {'name': 'Spent x', 'id': 'spent_factor', 'type': 'numeric'},
                        {'name': 'Dir x', 'id': 'direction_factor', 'type': 'numeric'},
                        {'name': 'Pressure x', 'id': 'pressure_factor', 'type': 'numeric'},
                        {'name': 'Dir Score', 'id': 'directional_score', 'type': 'numeric'},
                        {'name': 'Call Side %', 'id': 'call_share_of_call_chain', 'type': 'numeric'},
                        {'name': 'Put Side %', 'id': 'put_share_of_put_chain', 'type': 'numeric'},
                        {'name': 'Call Total %', 'id': 'call_share_of_total_chain', 'type': 'numeric'},
                        {'name': 'Put Total %', 'id': 'put_share_of_total_chain', 'type': 'numeric'},
                        {'name': 'Call W Strike', 'id': 'call_weighted_strike', 'type': 'numeric'},
                        {'name': 'Put W Strike', 'id': 'put_weighted_strike', 'type': 'numeric'},
                        {'name': 'OTM Call %', 'id': 'otm_call_share', 'type': 'numeric'},
                        {'name': 'OTM Put %', 'id': 'otm_put_share', 'type': 'numeric'},
                        {'name': 'Call Above %', 'id': 'call_above_spot_pct', 'type': 'numeric'},
                        {'name': 'Put Below %', 'id': 'put_below_spot_pct', 'type': 'numeric'},
                    ],
                    hidden_columns=[
                        'DTE',
                        'dte_factor',
                        'spot_factor',
                        'spent_factor',
                        'direction_factor',
                        'pressure_factor',
                        'directional_score',
                        'call_share_of_call_chain',
                        'put_share_of_put_chain',
                        'call_share_of_total_chain',
                        'put_share_of_total_chain',
                        'call_weighted_strike',
                        'put_weighted_strike',
                        'otm_call_share',
                        'otm_put_share',
                        'call_above_spot_pct',
                        'put_below_spot_pct',
                    ],
                    data=[],
                    page_size=20,
                    sort_action='native',
                    sort_mode='multi',
                    sort_by=[{'column_id': 'rank_score', 'direction': 'desc'}],
                    style_table=UNUSUAL_STYLE_TABLE,
                    style_cell=UNUSUAL_STYLE_CELL,
                    style_cell_conditional=UNUSUAL_STYLE_CELL_CONDITIONAL,
                    style_header=UNUSUAL_STYLE_HEADER,
                    style_data_conditional=UNUSUAL_STYLE_DATA_CONDITIONAL + [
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
                                "filter_query": '{flow_side} = "CALL"',
                                "column_id": "flow_side"
                            },
                            "color": "#7CFC98",
                            "fontWeight": "bold",
                        },
                        {
                            "if": {
                                "filter_query": '{flow_side} = "PUT"',
                                "column_id": "flow_side"
                            },
                            "color": "#FF8DA1",
                            "fontWeight": "bold",
                        },
                        {
                            "if": {
                                "filter_query": '{dominance_score} >= 0.50',
                                "column_id": "dominance_score"
                            },
                            "color": "#FFD700",
                            "fontWeight": "bold",
                        },
                        {
                            "if": {
                                "filter_query": '{bullish_pressure} >= 0.25',
                                "column_id": "bullish_pressure"
                            },
                            "color": "#7CFC98",
                            "fontWeight": "bold",
                        },
                        {
                            "if": {
                                "filter_query": '{bearish_pressure} >= 0.25',
                                "column_id": "bearish_pressure"
                            },
                            "color": "#FF8DA1",
                            "fontWeight": "bold",
                        },
                    ],
                )
            ],
            className="panel",
            style={'flex': '1', 'paddingRight': '20px'}),

            # ── Right panel: preview graph ───────────────────────────────
            html.Div([
                html.H3("Ticker Preview", style={'textAlign': 'center'}),
                dcc.Graph(
                    id='unusual-preview-graph',
                    figure=placeholder_fig("Pick a row to see the chain"),
                    config={'displayModeBar': False}
                )
            ],
            className="panel",
            style={'flex': '1', 'paddingLeft': '20px'})
        ],
        style={'display': 'flex', 'alignItems': 'flex-start'}),

    ], style={'padding': '20px'})


# ── Populate & filter table ───────────────────────────────────────────────────
@dash.callback(
    Output('unusual-table', 'data'),
    Input('ticker-search', 'value')
)
def update_unusual_data(ticker_search):
    df = get_unusual_report()

    if not df.empty:
        df = df[df["DTE"] >= 2].copy()

    if not df.empty:
        df = df[
            (df["total_spent"] >= 25000) &
            (df["dominance_score"] >= 0.10)
        ].copy()

    if df.empty:
        return []

    if ticker_search:
        term = ticker_search.strip().upper()
        df = df[df['ticker'].str.upper().str.contains(term, na=False)]

    return df.to_dict('records')


# ── Preview graph on row click ────────────────────────────────────────────────
@dash.callback(
    Output('unusual-preview-graph', 'figure'),
    Input('unusual-table', 'active_cell'),
    State('unusual-table', 'data'),
    State('unusual-table', 'page_current'),
    State('unusual-table', 'page_size'),
    prevent_initial_call=True
)
def preview_unusual(active_cell, rows, page_current, page_size):
    if not active_cell or not rows:
        return placeholder_fig("Pick a row to see the chain")

    page_current = page_current or 0
    page_size = page_size or 20
    abs_idx = page_current * page_size + active_cell['row']

    if abs_idx < 0 or abs_idx >= len(rows):
        return placeholder_fig("Pick a row to see the chain")

    row = rows[abs_idx]
    symbol = row.get('ticker')
    expiry = row.get('expiration_date')

    if not symbol:
        return placeholder_fig("Pick a row to see the chain")

    try:
        return make_option_chain_figure(
            symbol=symbol,
            show_unusual=True,
            highlight_expiry=expiry,
            view_mode="premium"
        )
    except Exception:
        return placeholder_fig(f"Error loading {symbol}")