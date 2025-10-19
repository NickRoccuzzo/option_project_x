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
        html.Div(
            dcc.Graph(
                id='oi-graph',
                figure=placeholder_fig("Type a ticker and press Enter"),
                config={'displayModeBar': False},
                style={'width': '100%', 'height': '700px'}
            ),
            className="panel",
            style={'width': '100%'}
        ),

    ], style={'padding': '20px'})


# Enhanced graph callback with hybrid live/DB logic
@dash.callback(
    [Output('oi-graph', 'figure'),
     Output('data-source-indicator', 'children')],
    Input('ticker-input', 'n_submit'),
    [State('ticker-input', 'value'),
     State('use-live-data', 'value')],
)
def update_graph(n_submit, symbol, live_list):
    if not n_submit or not symbol:
        return placeholder_fig("Type a ticker and press Enter"), ""

    # normalize input (defensive)
    if isinstance(symbol, list):
        symbol = symbol[0] if symbol else ""
    if isinstance(symbol, str) and "," in symbol:
        symbol = symbol.split(",")[0]
    symbol = symbol.strip().upper()

    use_live = 'live' in (live_list or [])
    show_unusual_flag = True  # <-- always show annotations

    # Debug logging (optional)
    import logging
    logger = logging.getLogger(__name__)
    logger.info(f"Viewer callback: symbol={symbol}, show_unusual={show_unusual_flag}, use_live={use_live}")

    in_db = ticker_in_db(symbol)

    if use_live:
        fig, error, source = make_live_option_chain_figure(symbol, show_unusual=show_unusual_flag)
        if error:
            indicator = f"⚠️ Error fetching live data: {error}"
            return placeholder_fig(indicator), indicator

        # (optional) show whether any callouts were actually found
        num_annotations = len(getattr(fig.layout, "annotations", []) or [])
        flow_status = " (no unusual volume found)" if num_annotations == 0 else f" ({num_annotations} events)"
        indicator = f"📡 Showing LIVE data for {symbol}{flow_status}"
        return fig, indicator

    elif in_db:
        fig = make_option_chain_figure(symbol, show_unusual=show_unusual_flag)
        num_annotations = len(getattr(fig.layout, "annotations", []) or [])
        flow_status = " (no unusual volume found)" if num_annotations == 0 else f" ({num_annotations} events)"
        indicator = f"💾 Showing cached data for {symbol}{flow_status}"
        return fig, indicator

    else:
        fig, error, source = make_live_option_chain_figure(symbol, show_unusual=show_unusual_flag)
        if error:
            indicator = f"⚠️ {symbol} not in database. Error fetching live: {error}"
            return placeholder_fig(indicator), indicator

        num_annotations = len(getattr(fig.layout, "annotations", []) or [])
        flow_status = " (no unusual volume found)" if num_annotations == 0 else f" ({num_annotations} events)"
        indicator = f"📡 {symbol} not in database → Showing LIVE data instead{flow_status}"
        return fig, indicator
