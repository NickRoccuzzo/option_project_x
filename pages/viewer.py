# File: option_project_x/pages/viewer.py
import numpy as np
import dash
import pandas as pd
import sqlite3
import plotly.graph_objects as go
import yfinance as yf
from dash import html, dcc, dash_table, Input, Output, State

from option_project_x.scripts.utils import make_option_chain_figure
from option_project_x.themes.app_theme import (
    placeholder_fig,
    ThemeColors,
    TABLE_STYLE_CELL,
    TABLE_STYLE_HEADER,
    TABLE_STYLE_DATA_CONDITIONAL,
    TABLE_STYLE_TABLE
)

# Register this file as a Dash page
dash.register_page(__name__, path='/', name='Home')

SQLITE_DB_PATH = 'options.db'


def get_tickers():
    """Fetch all available tickers from SQLite"""
    conn = sqlite3.connect(SQLITE_DB_PATH)
    df = pd.read_sql_query(
        "SELECT DISTINCT ticker FROM option_chain ORDER BY ticker", conn
    )
    conn.close()
    return df['ticker'].tolist()


def get_unusual_volume_for_ticker(ticker):
    """Get unusual volume data for a specific ticker."""
    if not ticker:
        return pd.DataFrame()

    conn = sqlite3.connect(SQLITE_DB_PATH)
    query = '''
    SELECT
        ticker,
        expiration_date,
        side,
        strike,
        volume,
        openInterest,
        unusualness,
        total_spent
    FROM unusual_volume_report
    WHERE ticker = ?
    ORDER BY expiration_date, side DESC, strike
    '''
    df = pd.read_sql_query(query, conn, params=[ticker.upper()])
    conn.close()

    if df.empty:
        return df

    # Format the data for display
    df['expiration_date'] = pd.to_datetime(df['expiration_date']).dt.strftime('%Y-%m-%d')
    df['strike_display'] = df.apply(lambda r: f"${r['strike']} {r['side'].upper()}", axis=1)

    # Format total_spent as currency
    if 'total_spent' in df.columns:
        df['total_spent_display'] = df['total_spent'].apply(
            lambda x: f"${x:,.0f}" if pd.notna(x) and x > 0 else ""
        )
    else:
        df['total_spent_display'] = ""

    return df


def layout():
    return html.Div([
        html.P(
            "Enter ticker below",
            style={
                "fontSize": "11px",
                "fontStyle": "italic",
                "marginBottom": "8px",
                "color": ThemeColors.TEXT_PRIMARY
            }
        ),

        # ticker entry + flow toggle
        dcc.Input(
            id='ticker-input',
            type='text',
            value='',
            placeholder="(AAPL, MSFT, etc...)",
            style={'width': '200px', 'marginBottom': '8px'}
        ),
        dcc.Checklist(
            id='show-unusual',
            options=[{'label': 'Show Option Flow', 'value': 'yes'}],
            value=[],
            inline=True,
            style={"fontSize": "13px", "fontStyle": "italic", 'marginBottom': '16px'}
        ),

        # Two-column flex: left=graph, right=unusual volume table
        html.Div([
            # Left panel: option chain graph
            html.Div(
                dcc.Graph(
                    id='oi-graph',
                    figure=placeholder_fig("Type a ticker and press Enter"),
                    config={'displayModeBar': False}
                ),
                className="panel",
                style={'flex': '3 1 0px', 'minWidth': '0'}
            ),

            # Right panel: unusual volume table
            html.Div([
                html.H3("Unusual Volume", style={
                    'textAlign': 'center',
                    'marginTop': 0,
                    'color': ThemeColors.TEXT_PRIMARY,
                    'fontSize': '16px',
                    'marginBottom': '10px'
                }),
                html.Div(id='unusual-volume-table')
            ],
                className="panel",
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


# Graph callback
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


# Unusual volume table callback
@dash.callback(
    Output('unusual-volume-table', 'children'),
    Input('ticker-input', 'n_submit'),
    State('ticker-input', 'value'),
    prevent_initial_call=True
)
def update_unusual_volume_table(n_submit, symbol):
    if not n_submit or not symbol:
        return html.Div(
            "Enter a ticker to see unusual volume data",
            style={'color': '#ccc', 'textAlign': 'center', 'marginTop': '40%'}
        )

    df = get_unusual_volume_for_ticker(symbol.strip().upper())

    if df.empty:
        return html.Div([
            html.P("No unusual volume found", style={
                'textAlign': 'center',
                'color': '#ccc',
                'fontStyle': 'italic',
                'marginTop': '40%'
            })
        ])

    # Create the table with relevant columns
    return dash_table.DataTable(
        data=df.to_dict('records'),
        columns=[
            {'name': 'Expiry', 'id': 'expiration_date'},
            {'name': 'Strike', 'id': 'strike_display'},
            {'name': 'Volume', 'id': 'volume'},
            {'name': 'OI', 'id': 'openInterest'},
            {'name': 'Total Spent', 'id': 'total_spent_display'},
        ],
        page_size=15,
        sort_action='native',
        style_table={
            **TABLE_STYLE_TABLE,
            "fontSize": "11px",
            "maxHeight": "400px",
            "overflowY": "auto"
        },
        style_cell={
            **TABLE_STYLE_CELL,
            "fontSize": "11px",
            "padding": "4px 6px",
            "textAlign": "center",
            "height": "28px"
        },
        style_header={
            **TABLE_STYLE_HEADER,
            "fontSize": "10px",
            "padding": "4px 6px",
            "fontWeight": "bold"
        },
        style_data_conditional=[
            # CALL entries in green
            {
                "if": {"filter_query": "{strike_display} contains CALL"},
                "backgroundColor": "rgba(40, 167, 69, 0.2)",
                "color": "white"
            },
            # PUT entries in red
            {
                "if": {"filter_query": "{strike_display} contains PUT"},
                "backgroundColor": "rgba(220, 53, 69, 0.2)",
                "color": "white"
            },
            *TABLE_STYLE_DATA_CONDITIONAL
        ]
    )