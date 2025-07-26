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
    strip_html,
    get_insider_transactions,
    get_institutional_holders
)
from option_project_x.themes.app_theme import placeholder_fig, ThemeColors, GRAPH_HEIGHT, INFO_BOX_TABLE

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

        # ticker entry + flow toggle
        dcc.Input(
            id='ticker-input',
            type='text',
            value='',
            placeholder="Type a ticker and press Enter",
            style={'width': '200px', 'marginBottom': '8px'}
        ),
        dcc.Checklist(
            id='show-unusual',
            options=[{'label': 'Show Option Flow', 'value': 'yes'}],
            value=[],
            inline=True,
            style={'marginBottom': '16px'}
        ),

        # two‐column flex: left=graph, right=info
        html.Div([
            # Left column: the option‑chain graph
            html.Div(
                dcc.Graph(
                    id='oi-graph',
                    figure=placeholder_fig("Type a ticker and press Enter"),
                    config={'displayModeBar': False}
                ),
                style={
                    'flex': '3 1 0px',
                    'minWidth': '0'
                }
            ),

            # Right column: the Info Panel
            html.Div([
                html.H3("Info Panel", style={'textAlign': 'center', 'marginTop': 0}),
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
                        'maxHeight': f'{GRAPH_HEIGHT}px',
                        'padding': '8px',
                        'backgroundColor': '#111',
                        'borderRadius': '4px'
                    }
                )
            ],
            style={
                'flex': '2 1 0px',
                'minWidth': '0',
                'marginLeft': '24px',
                'borderLeft': f'1px solid {ThemeColors.TEXT_PRIMARY}'
            })

        ],
        style={
            'display': 'flex',
            'alignItems': 'flex-start',
            'width': '100%',
            'minWidth': '0'
        }),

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
    return make_option_chain_figure(
        symbol.strip().upper(),
        show_unusual=('yes' in show_list)
    )


# ─── Info‐panel callback ────────────────────────────────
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
            style={'color': '#ccc', 'textAlign': 'center', 'marginTop': '40%'}
        )

    sym = symbol.strip().upper()

    if tab == 'news':
        items = get_top_news(sym)
        return html.Div([
            html.Div([
                html.A(item['title'], href=item['link'], target='_blank',
                       style={'fontWeight': 'bold', 'color': '#ffa'}),
                html.Div(f"{item['provider']}  |  {item['date']}",
                         style={'fontSize': '10px', 'opacity': 0.6}),
                html.P(strip_html(item['summary']),
                       style={'marginTop': '4px', 'marginBottom': '16px'})
            ], style={
                'borderBottom': '1px solid #333',
                'paddingBottom': '12px'
            })
            for item in items
        ], style={'paddingRight': '4px'})



    elif tab == 'insiders':
        df = get_insider_transactions(sym)

        if df.empty:
            return html.Div(
                "No insider transactions data available",
                style={'color': '#ccc', 'textAlign': 'center', 'marginTop': '40%'}
            )

        # drop URL/Transaction if you still want:
        df = df.drop(columns=["URL Text", "Transaction"], errors="ignore")

        return dash_table.DataTable(
            data=df.to_dict('records'),
            columns=[{"name": c, "id": c} for c in df.columns],
            **INFO_BOX_TABLE
        )


    elif tab == 'holders':
        df = get_institutional_holders(sym)
        if df.empty:
            return html.Div("No institutional‐holders data available",
                            style={'color': '#ccc', 'textAlign': 'center', 'marginTop': '40%'})

        return dash_table.DataTable(
            data=df.to_dict('records'),
            columns=[{"name": c, "id": c} for c in df.columns],
            **INFO_BOX_TABLE

        )

    return no_update