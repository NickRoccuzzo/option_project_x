# File: option_project_x/pages/viewer.py
import numpy as np
import dash
import pandas as pd
import sqlite3
import plotly.graph_objects as go
import yfinance as yf
from dash import html, dcc, dash_table, Input, Output, State, no_update

from option_project_x.scripts.utils import (
    make_option_chain_figure,
    get_top_news,
    get_insider_transactions,
    get_institutional_holders
)
from option_project_x.themes.app_theme import placeholder_fig

# Register this file as a Dash page
# Multipage support in app.py will pick up this module
dash.register_page(__name__, path='/', name='Home')

SQLITE_DB_PATH = 'options.db'

# // -- Fetch all available tickers from SQLite
def get_tickers():
    conn = sqlite3.connect(SQLITE_DB_PATH)
    df = pd.read_sql_query(
        "SELECT DISTINCT ticker FROM option_chain ORDER BY ticker", conn
    )
    conn.close()
    return df['ticker'].tolist()


# // -- Get option chain data
def get_option_data(symbol):
    conn = sqlite3.connect(SQLITE_DB_PATH)
    query = '''
    SELECT
      expiration_date,
      call_strike_OI,
      call_volume_OI,
      call_OI_OI,
      put_strike_OI,
      put_volume_OI,
      put_OI_OI,
      call_OI_sum,
      put_OI_sum
    FROM option_chain
    WHERE ticker = ?
    ORDER BY expiration_date
    '''
    df = pd.read_sql_query(query, conn, params=[symbol])
    conn.close()
    df['expiration_date'] = pd.to_datetime(df['expiration_date']).dt.normalize()
    return df


# 3) Fetch unusual volume entries for annotations
def get_unusual_volume(symbol):
    conn = sqlite3.connect(SQLITE_DB_PATH)
    query = '''
    SELECT expiration_date, side, strike, volume
    FROM unusual_volume_report
    WHERE ticker = ?
    '''
    df = pd.read_sql_query(query, conn, params=[symbol])
    conn.close()
    df['expiration_date'] = pd.to_datetime(df['expiration_date']).dt.normalize()
    return df


# Page layout function called by Dash Pages
def layout():
    return html.Div([
        html.H2("Option Chain Viewer"),

        # Ticker input & unusual toggle
        dcc.Input(
            id='ticker-input', type='text', value='',
            placeholder="Search your ticker…",
            style={'width': '200px', 'marginBottom': '10px'}
        ),
        dcc.Checklist(
            id='show-unusual',
            options=[{'label': 'Show Option Flow', 'value': 'yes'}],
            value=[], inline=True,
            style={'margin': '10px 0'}
        ),

        # Two-column container
        html.Div([
            # Left: Option chain graph
            html.Div(
                dcc.Graph(
                    id='oi-graph',
                    figure=placeholder_fig("Type a ticker and press Enter"),
                    config={'displayModeBar': False}
                ),
                style={'flex': 1}
            ),

            # Right: Info Box with tabs
            html.Div([
                html.H3("Info Panel", style={'textAlign': 'center'}),
                dcc.Tabs(
                    id='info-tabs',
                    value='news',
                    children=[
                        dcc.Tab(label='Top News',             value='news'),
                        dcc.Tab(label='Insider Transactions', value='insiders'),
                        dcc.Tab(label='Institutional Holders',value='holders'),
                    ]
                ),
                html.Div(
                    id='info-content',
                    style={
                        'overflowY': 'auto',
                        'maxHeight': '400px',
                        'padding': '10px',
                        'backgroundColor': '#111',
                        'borderRadius': '4px'
                    }
                )
            ], style={'flex': 1, 'paddingLeft': '20px'})
        ], style={'display': 'flex', 'alignItems': 'flex-start'}),

    ], style={'padding': '20px'})


# ─── Graph callback ─────────────────────────────────────
@dash.callback(
    Output('oi-graph', 'figure'),
    Input('ticker-input', 'n_submit'),
    Input('show-unusual', 'value'),
    State('ticker-input', 'value'),
)
def update_graph(n_submit, show_list, symbol):
    if not n_submit or not symbol:
        return placeholder_fig("Type a ticker and press Enter")
    return make_option_chain_figure(symbol.strip().upper(), show_unusual=('yes' in show_list))


# ─── Info-box callback ───────────────────────────────────
@dash.callback(
    Output('info-content', 'children'),
    Input('info-tabs', 'value'),
    Input('ticker-input', 'n_submit'),
    State('ticker-input', 'value'),
    prevent_initial_call=True
)
def render_info(tab, n_submit, symbol):
    if not n_submit or not symbol:
        return html.Div(
            "Type a ticker and press Enter",
            style={'color': '#ccc', 'textAlign': 'center'}
        )

    sym = symbol.strip().upper()

    if tab == 'news':
        items = get_top_news(sym)
        return html.Div([
            html.Div([
                html.A(item['title'], href=item['link'], target='_blank',
                       style={'fontWeight': 'bold', 'color': '#ffa'}),
                html.Div(f"{item['provider']}  |  {item['date']}",
                         style={'fontSize': '10px', 'opacity': 0.7}),
                html.P(item['summary'], style={'marginTop': '4px', 'marginBottom': '12px'})
            ], style={
                'marginBottom': '20px',
                'borderBottom': '1px solid #444',
                'paddingBottom': '10px'
            })
            for item in items
        ], style={'padding': '5px'})

    elif tab == 'insiders':
        df = get_insider_transactions(sym)
        return dash_table.DataTable(
            data=df.to_dict('records'),
            columns=[{"name": c, "id": c} for c in df.columns],
            style_table={'overflowX': 'auto'},
            style_cell={'textAlign': 'left', 'padding': '4px', 'fontSize': '12px'},
            style_header={'backgroundColor': '#222', 'fontWeight': 'bold'}
        )

    elif tab == 'holders':
        df = get_institutional_holders(sym)
        return dash_table.DataTable(
            data=df.to_dict('records'),
            columns=[{"name": c, "id": c} for c in df.columns],
            style_table={'overflowX': 'auto'},
            style_cell={'textAlign': 'left', 'padding': '4px', 'fontSize': '12px'},
            style_header={'backgroundColor': '#222', 'fontWeight': 'bold'}
        )

    return no_update