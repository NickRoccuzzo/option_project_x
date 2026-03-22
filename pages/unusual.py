import dash
import sqlite3
import pandas as pd
import numpy as np

from dash import html, dcc, Input, Output, State
from dash import dash_table
from dash.dash_table.Format import Format, Group, Scheme, Symbol

from option_project_x.scripts.utils import make_option_chain_figure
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

default_db = 'options.db'

MONEY_FMT = Format(
    symbol=Symbol.yes,
    symbol_prefix='$',
    group=Group.yes,
    group_delimiter=',',
    scheme=Scheme.fixed,
    precision=0
)


def get_unusual_report(db_path=default_db) -> pd.DataFrame:
    """
    Returns a ranked unusual-options view with one row per (ticker, expiration_date).

    Columns:
        ticker, expiration_date, spot_price, DTE,
        call_spent, put_spent, total_spent, rank_score

    Ranking formula:
        rank_score = total_spent * dte_factor * spot_factor

    Where:
        dte_factor   = 1 + 0.50 * dte_pct     (farther expiry → higher)
        spot_factor  = 1 + 0.50 * (1-spot_pct) (lower spot price → higher)

    Both factors are global percentile ranks across all rows so neither
    dominates the other regardless of raw magnitude.
    """
    conn = sqlite3.connect(db_path)
    df = pd.read_sql_query(
        """
        SELECT
            u.ticker,
            u.expiration_date,
            u.side,
            u.total_spent,
            oc.spot_price
        FROM unusual_volume_report u
        LEFT JOIN option_chain oc
          ON u.ticker = oc.ticker
         AND u.expiration_date = oc.expiration_date
        """,
        conn
    )
    conn.close()

    if df.empty:
        return df

    # ── Normalize types ───────────────────────────────────────────────────
    df["expiration_date"] = pd.to_datetime(df["expiration_date"], errors="coerce")
    df["side"]            = df["side"].astype(str).str.strip().str.lower()
    df["total_spent"]     = pd.to_numeric(df["total_spent"],  errors="coerce").fillna(0.0)
    df["spot_price"]      = pd.to_numeric(df["spot_price"],   errors="coerce")

    # ── DTE (business days to expiry) ─────────────────────────────────────
    today = np.datetime64(pd.Timestamp.today().normalize(), 'D')
    df["DTE"] = np.busday_count(today, df["expiration_date"].values.astype("datetime64[D]"))

    # ── Pivot: one row per ticker+expiry, call_spent / put_spent columns ──
    call_df = (
        df[df["side"] == "call"]
        .groupby(["ticker", "expiration_date"], as_index=False)
        .agg(call_spent=("total_spent", "sum"), spot_price=("spot_price", "max"), DTE=("DTE", "min"))
    )
    put_df = (
        df[df["side"] == "put"]
        .groupby(["ticker", "expiration_date"], as_index=False)
        .agg(put_spent=("total_spent", "sum"))
    )

    g = pd.merge(call_df, put_df, on=["ticker", "expiration_date"], how="outer")

    # Fill sides that had no unusual rows with 0
    g["call_spent"] = g["call_spent"].fillna(0.0)
    g["put_spent"]  = g["put_spent"].fillna(0.0)

    # Carry spot/DTE across from whichever side had data
    if "spot_price" not in g.columns:
        g["spot_price"] = np.nan
    if "DTE" not in g.columns:
        g["DTE"] = 0

    g["total_spent"] = g["call_spent"] + g["put_spent"]
    g = g[g["total_spent"] > 0].copy()

    if g.empty:
        return g

    # ── Ranking ───────────────────────────────────────────────────────────
    # Farther expiry → higher rank
    dte_pct    = g["DTE"].rank(pct=True).fillna(0.0)
    dte_factor = 1.0 + 0.50 * dte_pct                   # up to +50%

    # Lower spot price → higher rank  (invert the percentile)
    spot_pct    = g["spot_price"].rank(pct=True).fillna(0.5)
    spot_factor = 1.0 + 0.50 * (1.0 - spot_pct)         # up to +50%

    g["rank_score"] = g["total_spent"] * dte_factor * spot_factor

    # Keep debug columns (hidden in table)
    g["dte_factor"]  = dte_factor.round(3)
    g["spot_factor"] = spot_factor.round(3)

    # Sort strongest first
    g = g.sort_values("rank_score", ascending=False).reset_index(drop=True)

    # Format expiry for display after all date math is done
    g["expiration_date"] = g["expiration_date"].dt.strftime("%Y-%m-%d")

    return g


def layout():
    return html.Div([
        html.P(
            "* Ranked by total premium spent × farther expiry × lower spot price. "
            "Call $ and Put $ show the raw unusual premium on each side independently.",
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
                        {'name': 'Ticker',  'id': 'ticker'},
                        {'name': 'Expiry',  'id': 'expiration_date'},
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
                            'name': 'Rank $',
                            'id': 'rank_score',
                            'type': 'numeric',
                            'format': MONEY_FMT
                        },
                        # Hidden debug
                        {'name': 'DTE',        'id': 'DTE',         'type': 'numeric'},
                        {'name': 'DTE x',      'id': 'dte_factor',  'type': 'numeric'},
                        {'name': 'Spot x',     'id': 'spot_factor', 'type': 'numeric'},
                    ],
                    hidden_columns=['DTE', 'dte_factor', 'spot_factor'],
                    data=[],
                    page_size=20,
                    sort_action='native',
                    sort_mode='multi',
                    sort_by=[{'column_id': 'rank_score', 'direction': 'desc'}],
                    style_table=UNUSUAL_STYLE_TABLE,
                    style_cell=UNUSUAL_STYLE_CELL,
                    style_cell_conditional=UNUSUAL_STYLE_CELL_CONDITIONAL,
                    style_header=UNUSUAL_STYLE_HEADER,
                    style_data_conditional=UNUSUAL_STYLE_DATA_CONDITIONAL,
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
    page_size    = page_size    or 20
    abs_idx      = page_current * page_size + active_cell['row']

    if abs_idx < 0 or abs_idx >= len(rows):
        return placeholder_fig("Pick a row to see the chain")

    row    = rows[abs_idx]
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