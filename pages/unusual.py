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


def get_unusual_report(db_path=default_db) -> pd.DataFrame:
    """
    Returns a ranked, grouped unusual-options view:
      - 1 row per (ticker, expiration_date)
      - structure determined by strike vs spot_price with precedence:
          * CALL above spot => BULLISH (wins)
          * PUT below spot  => BEARISH
          * PUT above spot  => BEARISH (watch)
      - ranking:
          rank_score = side_spent * dte_factor * concentration_factor

        where:
          side_spent = bullish-premium if BULLISH else bearish-premium if BEARISH
          dte_factor rewards farther expirations vs peers
          concentration_factor rewards expiries that dominate a ticker’s premium across expirations
    """
    conn = sqlite3.connect(db_path)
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
          ON u.ticker = oc.ticker
         AND u.expiration_date = oc.expiration_date
        """,
        conn
    )
    conn.close()

    if df.empty:
        return df

    # -----------------------------
    # Parse / normalize
    # -----------------------------
    df["expiration_date"] = pd.to_datetime(df["expiration_date"], errors="coerce")
    df["side_u"] = df["side"].astype(str).str.strip().str.upper()
    df["strike"] = pd.to_numeric(df["strike"], errors="coerce")
    df["spot_price"] = pd.to_numeric(df["spot_price"], errors="coerce")
    df["total_spent"] = pd.to_numeric(df["total_spent"], errors="coerce").fillna(0.0)

    # Compute DTE (business days)
    today = np.datetime64(pd.Timestamp.today().normalize(), 'D')
    exp = df["expiration_date"].values.astype("datetime64[D]")
    df["DTE"] = np.busday_count(today, exp)

    # Format date for display
    df["expiration_date"] = df["expiration_date"].dt.strftime("%Y-%m-%d")

    # -----------------------------
    # Spot-based signal rules
    # -----------------------------
    spot_ok = df["spot_price"].notna() & (df["spot_price"] > 0)

    call_above = spot_ok & (df["side_u"] == "CALL") & (df["strike"] > df["spot_price"])
    put_below  = spot_ok & (df["side_u"] == "PUT")  & (df["strike"] < df["spot_price"])

    # PUT above spot: split by how deep ITM it is.
    # A PUT struck >DEEP_ITM_THRESHOLD above spot is almost certainly deep-ITM
    # premium collection (synthetic long / wheel), NOT a directional bearish bet.
    # Tune DEEP_ITM_THRESHOLD to taste (default 0.25 = 25% above spot).
    DEEP_ITM_THRESHOLD = 0.25
    put_above_raw    = spot_ok & (df["side_u"] == "PUT") & (df["strike"] > df["spot_price"])
    strike_pct_above = (df["strike"] - df["spot_price"]) / df["spot_price"]
    put_deep_itm     = put_above_raw & (strike_pct_above >= DEEP_ITM_THRESHOLD)  # reclassify -> BULLISH
    put_above        = put_above_raw & (strike_pct_above <  DEEP_ITM_THRESHOLD)  # stays BEARISH

    # Score rows (we'll group to 1 row per ticker+expiry)
    df["bull_spent"] = df["total_spent"].where(call_above | put_deep_itm, 0.0)
    df["bear_spent"] = df["total_spent"].where(put_below | put_above, 0.0)

    # Drop rows that don't match any of the patterns
    df = df[(call_above | put_below | put_above | put_deep_itm)].copy()
    if df.empty:
        return df

    # -----------------------------
    # Group to one row per ticker+expiry
    # -----------------------------
    g = df.groupby(["ticker", "expiration_date"], as_index=False).agg(
        spot_price=("spot_price", "max"),
        bull_spent=("bull_spent", "sum"),
        bear_spent=("bear_spent", "sum"),
        DTE=("DTE", "min"),
    )

    # Precedence: if bullish-call-above exists, structure is bullish
    g["structure"] = np.where(
        g["bull_spent"] > 0, "BULLISH",
        np.where(g["bear_spent"] > 0, "BEARISH", "NEUTRAL")
    )

    # -----------------------------
    # Ranking components
    # -----------------------------
    # Base "winning-side" premium
    g["side_spent"] = np.where(g["structure"] == "BULLISH", g["bull_spent"], g["bear_spent"])
    g["side_spent"] = pd.to_numeric(g["side_spent"], errors="coerce").fillna(0.0)

    # 1) DTE factor: farther out = stronger vs peers (smooth percentile)
    dte_pct = g["DTE"].rank(pct=True).fillna(0.0)      # 0..1
    dte_factor = 1.0 + 0.50 * dte_pct                  # up to +50%

    # 2) Concentration factor:
    #    "How big is this expiry's premium vs other expiries for this ticker?"
    ticker_total = g.groupby("ticker")["side_spent"].transform("sum").replace(0, np.nan)
    g["premium_share"] = (g["side_spent"] / ticker_total).fillna(0.0)  # 0..1

    # Use within-ticker percentile of premium_share so each ticker is judged against itself.
    share_pct = g.groupby("ticker")["premium_share"].rank(pct=True).fillna(0.0)  # 0..1
    concentration_factor = 1.0 + 0.60 * share_pct                                # up to +60%

    # Final rank score
    g["rank_score"] = g["side_spent"] * dte_factor * concentration_factor

    # Sort by strength (not expiry)
    g = g.sort_values(["rank_score"], ascending=False).reset_index(drop=True)

    # Optional: keep debug columns (hidden in table)
    g["dte_factor"] = dte_factor.round(3)
    g["concentration_factor"] = concentration_factor.round(3)
    g["premium_share_pct"] = (g["premium_share"] * 100.0).round(1)

    return g


def layout():
    return html.Div([
        html.P(
            "* Focus: CALLS above spot (bullish priority), PUTS below spot (bearish), PUTS above spot (bearish watch). "
            "Ranked by premium spent + farther expiries + premium concentration vs other expiries for the same ticker.",
            style={
                "fontSize": "11px",
                "fontStyle": "italic",
                "marginBottom": "8px",
                "color": ThemeColors.TEXT_PRIMARY
            }
        ),

        html.Div([
            # Left panel: search + table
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
                        {'name': 'Type',   'id': 'structure'},

                        {
                            'name': 'Rank $',
                            'id': 'rank_score',
                            'type': 'numeric',
                            'format': Format(
                                symbol=Symbol.yes,
                                symbol_prefix='$',
                                group=Group.yes,
                                group_delimiter=',',
                                scheme=Scheme.fixed,
                                precision=0
                            )
                        },
                        {
                            'name': 'Bull $',
                            'id': 'bull_spent',
                            'type': 'numeric',
                            'format': Format(
                                symbol=Symbol.yes,
                                symbol_prefix='$',
                                group=Group.yes,
                                group_delimiter=',',
                                scheme=Scheme.fixed,
                                precision=0
                            )
                        },
                        {
                            'name': 'Bear $',
                            'id': 'bear_spent',
                            'type': 'numeric',
                            'format': Format(
                                symbol=Symbol.yes,
                                symbol_prefix='$',
                                group=Group.yes,
                                group_delimiter=',',
                                scheme=Scheme.fixed,
                                precision=0
                            )
                        },

                        # Spot: fixed 2 decimals
                        {
                            'name': 'Spot',
                            'id': 'spot_price',
                            'type': 'numeric',
                            'format': Format(scheme=Scheme.fixed, precision=2)
                        },

                        {'name': 'DTE', 'id': 'DTE', 'type': 'numeric'},

                        # Debug (hidden)
                        {'name': 'Share %', 'id': 'premium_share_pct', 'type': 'numeric'},
                        {'name': 'DTE x', 'id': 'dte_factor', 'type': 'numeric'},
                        {'name': 'Conc x', 'id': 'concentration_factor', 'type': 'numeric'},
                    ],
                    hidden_columns=['DTE', 'premium_share_pct', 'dte_factor', 'concentration_factor'],
                    data=[],
                    page_size=20,
                    sort_action='native',
                    sort_mode='multi',
                    sort_by=[{'column_id': 'rank_score', 'direction': 'desc'}],
                    style_table=UNUSUAL_STYLE_TABLE,
                    style_cell=UNUSUAL_STYLE_CELL,
                    style_cell_conditional=UNUSUAL_STYLE_CELL_CONDITIONAL,
                    style_header=UNUSUAL_STYLE_HEADER,

                    # Add explicit bullish/bearish “boxes” (overrides theme if needed)
                    style_data_conditional=(
                        UNUSUAL_STYLE_DATA_CONDITIONAL
                        + [
                            {
                                "if": {"filter_query": '{structure} = "BULLISH"', "column_id": "structure"},
                                "backgroundColor": "#32a852",
                                "color": "#ffffff",
                                "fontWeight": "bold",
                                "textAlign": "center",
                            },
                            {
                                "if": {"filter_query": '{structure} = "BEARISH"', "column_id": "structure"},
                                "backgroundColor": "#de3557",
                                "color": "#ffffff",
                                "fontWeight": "bold",
                                "textAlign": "center",
                            },
                        ]
                    )
                )
            ],
            className="panel",
            style={'flex': '1', 'paddingRight': '20px'}),

            # Right panel: preview graph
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


# Populate & filter the table data
@dash.callback(
    Output('unusual-table', 'data'),
    Input('ticker-search', 'value')
)
def update_unusual_data(ticker_search):
    df = get_unusual_report()

    # Optional: ignore super-near expiries
    if not df.empty:
        df = df[df["DTE"] >= 2].copy()

    if df.empty:
        return []

    if ticker_search:
        term = ticker_search.strip().upper()
        df = df[df['ticker'].str.upper().str.contains(term, na=False)]

    return df.to_dict('records')


# Preview callback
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
    structure = (row.get('structure') or "").strip().upper()

    if not symbol:
        return placeholder_fig("Pick a row to see the chain")

    try:
        return make_option_chain_figure(
            symbol=symbol,
            show_unusual=True,
            highlight_expiry=expiry,
            highlight_structure=structure,
            view_mode="premium"
        )
    except Exception:
        return placeholder_fig(f"Error loading {symbol}")