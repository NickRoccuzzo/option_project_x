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
# Fetch all available tickers from SQLite
def get_tickers():
    conn = sqlite3.connect(SQLITE_DB_PATH)
    df = pd.read_sql_query(
        "SELECT DISTINCT ticker FROM option_chain ORDER BY ticker", conn
    )
    conn.close()
    return df['ticker'].tolist()


# Page layout
def layout():
    return html.Div([
        html.P(
            "Ticker Search",
            style={
                "fontSize": "13px",  # make it smaller
                "fontStyle": "italic",  # italicize
                "marginBottom": "8px",  # give a bit of breathing room
                "color": ThemeColors.TEXT_PRIMARY
            }
        ),

        # ticker entry + flow toggle
        dcc.Input(
            id='ticker-input',
            type='text',
            value='',
            placeholder="AAPL, TSLA, etc...",
            style={'width': '200px', 'marginBottom': '8px'}
        ),
        dcc.Checklist(
            id='show-unusual',
            options=[{'label': 'Show Option Flow', 'value': 'yes'}],
            value=[],
            inline=True,
            style={"fontSize": "15px", "fontStyle": "italic", 'marginBottom': '16px'}
        ),

        # two‑column flex: left=graph, right=info
        html.Div([

            # ─── LEFT PANEL: the option‑chain graph ───
            html.Div(
                dcc.Graph(
                    id='oi-graph',
                    figure=placeholder_fig("Type a ticker and press Enter"),
                    config={'displayModeBar': False}
                ),
                className="panel",
                style={'flex': '3 1 0px', 'minWidth': '0'}
            ),

            # ─── RIGHT PANEL: the Info Panel ──────────
            html.Div(
                [
                    html.H3("Info Panel", style={'textAlign': 'center', 'marginTop': 0}),

                    dcc.Tabs(
                        id='info-tabs',
                        value='news',
                        style={
                            'backgroundColor': '#1a1a1a',
                            'borderBottom': '1px solid #333',
                            'marginBottom': '12px'
                        },
                        children=[
                            dcc.Tab(
                                label='📰 Top News',
                                value='news',
                                style={
                                    'padding': '8px 16px',
                                    'backgroundColor': '#222',
                                    'color': '#aaa',
                                    'border': 'none',
                                    'borderBottom': '2px solid transparent'
                                },
                                selected_style={
                                    'padding': '8px 16px',
                                    'backgroundColor': '#111',
                                    'color': '#fff',
                                    'fontWeight': 'bold',
                                    'borderBottom': f'2px solid {ThemeColors.ACCENT}'
                                }
                            ),
                            dcc.Tab(
                                label='💼 Insider Transactions',
                                value='insiders',
                                style={
                                    'padding': '8px 16px',
                                    'backgroundColor': '#222',
                                    'color': '#aaa',
                                    'border': 'none',
                                    'borderBottom': '2px solid transparent'
                                },
                                selected_style={
                                    'padding': '8px 16px',
                                    'backgroundColor': '#111',
                                    'color': '#fff',
                                    'fontWeight': 'bold',
                                    'borderBottom': f'2px solid {ThemeColors.ACCENT}'
                                }
                            ),
                            dcc.Tab(
                                label='🏛️ Institutional Holders',
                                value='holders',
                                style={
                                    'padding': '8px 16px',
                                    'backgroundColor': '#222',
                                    'color': '#aaa',
                                    'border': 'none',
                                    'borderBottom': '2px solid transparent'
                                },
                                selected_style={
                                    'padding': '8px 16px',
                                    'backgroundColor': '#111',
                                    'color': '#fff',
                                    'fontWeight': 'bold',
                                    'borderBottom': f'2px solid {ThemeColors.ACCENT}'
                                }
                            ),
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
                className="panel",
                style={
                    'flex': '2 1 0px',
                    'minWidth': '0',
                    'marginLeft': '24px',
                    'borderLeft': f'1px solid {ThemeColors.TEXT_PRIMARY}'
                }
            ),

        ], style={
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

        # 1) drop either "URL" or "URL Text" if they exist
        df = df.drop(columns=["URL", "URL Text", "Transaction", "Ownership"], errors="ignore")

        # 2) build up our conditional‐style list
        #    start by copying whatever you already have in INFO_BOX_TABLE
        base_styles = INFO_BOX_TABLE.copy()
        cond = base_styles.get("style_data_conditional", []).copy()
        cond += [

            # any cell in the Text column containing "Sale" → red text
            {
                "if": {
                    "filter_query": '{Text} contains "Sale"',
                    "column_id": "Text",
                },
                "color": "#f54242",
            },

            # any cell in the Text column containing "Purchase" → green text
            {
                "if": {
                    "filter_query": '{Text} contains "Purchase"',
                    "column_id": "Text",
                },
                "color": "#75f542",
            },
        ]

        base_styles["style_data_conditional"] = cond

        # 3) hand everything back to Dash
        return dash_table.DataTable(
            data=df.to_dict("records"),
            columns=[{"name": c, "id": c} for c in df.columns],
            **base_styles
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