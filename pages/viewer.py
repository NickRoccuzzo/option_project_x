# File: option_project_x/pages/viewer.py
import numpy as np
import dash
import pandas as pd
import sqlite3
import plotly.graph_objects as go
import yfinance as yf
from dash import html, dcc, Input, Output, State

from option_project_x.scripts.utils import make_option_chain_figure
from option_project_x.scripts.live_query import make_live_option_chain_figure
from option_project_x.themes.app_theme import placeholder_fig, ThemeColors
from option_project_x.scripts.price_history import get_ticker_info, get_price_data, make_price_figure

# Register this file as a Dash page
dash.register_page(__name__, path='/', name='Home')

SQLITE_DB_PATH = 'options.db'


def ticker_in_db(ticker: str) -> bool:
    """Check if ticker exists in the database."""
    if not ticker:
        return False
    conn = sqlite3.connect(SQLITE_DB_PATH)
    df = pd.read_sql_query(
        "SELECT COUNT(*) as cnt FROM option_chain WHERE ticker = ?",
        conn,
        params=[ticker.upper()]
    )
    conn.close()
    return df['cnt'].iloc[0] > 0


def layout():
    return html.Div([
        html.P(
            "Enter ticker below | Toggle 'Live Query' for real-time data |",
            style={
                "fontSize": "11px",
                "fontStyle": "italic",
                "marginBottom": "8px",
                "color": ThemeColors.TEXT_PRIMARY
            }
        ),

        # ticker entry + controls in a cleaner row
        html.Div([
            dcc.Input(
                id='ticker-input',
                type='text',
                value='',
                placeholder="(AAPL, MSFT, etc...)",
                style={
                    'width': '200px',
                    'marginRight': '15px',
                    'padding': '6px 10px',
                    'borderRadius': '4px',
                    'border': '1px solid #495057',
                    'backgroundColor': '#495057',
                    'color': 'white'
                }
            ),

            dcc.Checklist(
                id='use-live-data',
                options=[{'label': ' Live Query', 'value': 'live'}],
                value=[],
                inline=True,
                style={
                    "fontSize": "13px",
                    "fontWeight": "bold",
                    "marginRight": "15px",
                    "color": "#ff6b6b"
                }
            ),
        ], style={
            'display': 'flex',
            'alignItems': 'center',
            'marginBottom': '16px'
        }),

        # Status indicator
        html.Div(id='data-source-indicator', style={
            'fontSize': '11px',
            'fontStyle': 'italic',
            'marginBottom': '12px',
            'color': '#6c757d',
            'padding': '6px 10px',
            'backgroundColor': 'rgba(108, 117, 125, 0.1)',
            'borderRadius': '4px',
            'border': '1px solid rgba(108, 117, 125, 0.2)'
        }),

        # Full-width chart (no side table anymore)
        html.Div([
            html.Div(
                dcc.Graph(
                    id='price-graph',
                    figure=placeholder_fig("Price history will appear here"),
                    config={'displayModeBar': False},
                    style={'width': '100%', 'height': '700px'}
                ),
                className="panel",
                style={'flex': '1 1 0%', 'minWidth': '0'}
            ),
            html.Div(
                dcc.Graph(
                    id='oi-graph',
                    figure=placeholder_fig("Type a ticker and press Enter"),
                    config={'displayModeBar': False},
                    style={'width': '100%', 'height': '700px'}
                ),
                className="panel",
                style={'flex': '1 1 0%', 'minWidth': '0', 'marginLeft': '16px'}
            ),
        ], style={
            'display': 'flex',
            'gap': '16px',
            'alignItems': 'stretch',
            'width': '100%'
        }),

    ], style={'padding': '20px'})


# Enhanced graph callback with hybrid live/DB logic
@dash.callback(
    [Output('oi-graph', 'figure'),
     Output('price-graph', 'figure'),
     Output('data-source-indicator', 'children')],
    Input('ticker-input', 'n_submit'),
    [State('ticker-input', 'value'),
     State('use-live-data', 'value')],
)
def update_graph(n_submit, symbol, live_list):
    if not n_submit or not symbol:
        return (
            placeholder_fig("Type a ticker and press Enter"),
            placeholder_fig("Price history will appear here"),
            ""
        )

    # normalize ticker (defensive)
    if isinstance(symbol, list):
        symbol = symbol[0] if symbol else ""
    if isinstance(symbol, str) and "," in symbol:
        symbol = symbol.split(",")[0]
    symbol = symbol.strip().upper()

    # ----- LEFT: Price History (always from nightly pricehistory DB) -----
    # default period for v1; we can add buttons later
    period = "90d"

    info = get_ticker_info(symbol)
    if not info:
        price_fig = placeholder_fig(f"No price data for {symbol} (lookup failed)")
        price_status = "⚠️ Price: not found"
    else:
        df_price = get_price_data(info["ticker_id"], period=period)
        if df_price.empty:
            price_fig = placeholder_fig(f"No OHLCV rows for {symbol}")
            price_status = "⚠️ Price: 0 rows"
        else:
            price_fig = make_price_figure(
                df_price, info, period=period, show_volume=True,
                ema_periods=(20, 50, 100, 200), chart_type="candles"
            )
            price_status = "📈 Price: DB"

    # ----- RIGHT: Options OI (DB by default, LIVE if toggled) -----
    use_live = 'live' in (live_list or [])
    show_unusual_flag = True  # always show annotations

    in_db = ticker_in_db(symbol)
    if use_live:
        fig_options, error, _ = make_live_option_chain_figure(symbol, show_unusual=show_unusual_flag)
        if error:
            options_fig = placeholder_fig(f"Error fetching live: {error}")
            options_status = "⚠️ Options: LIVE error"
        else:
            num_ann = len(getattr(fig_options.layout, "annotations", []) or [])
            suffix = " (no unusual volume found)" if num_ann == 0 else f" ({num_ann} events)"
            options_fig = fig_options
            options_status = f"📡 Options: LIVE{suffix}"

    elif in_db:
        fig_options = make_option_chain_figure(symbol, show_unusual=show_unusual_flag)
        num_ann = len(getattr(fig_options.layout, "annotations", []) or [])
        suffix = " (no unusual volume found)" if num_ann == 0 else f" ({num_ann} events)"
        options_fig = fig_options
        options_status = f"💾 Options: DB{suffix}"

    else:
        fig_options, error, _ = make_live_option_chain_figure(symbol, show_unusual=show_unusual_flag)
        if error:
            options_fig = placeholder_fig(f"{symbol} not in DB. Live error: {error}")
            options_status = "⚠️ Options: DB miss → LIVE error"
        else:
            num_ann = len(getattr(fig_options.layout, "annotations", []) or [])
            suffix = " (no unusual volume found)" if num_ann == 0 else f" ({num_ann} events)"
            options_fig = fig_options
            options_status = f"📡 Options: DB miss → LIVE{suffix}"

    status_line = f"{price_status} | {options_status}"
    return options_fig, price_fig, status_line
