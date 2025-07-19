# File: pages/unusual.py

import dash
import sqlite3
import pandas as pd
import numpy as np

from dash import html, dcc, Input, Output, State, no_update
from dash import dash_table
from dash.dash_table.Format import Format, Group, Scheme, Symbol

import plotly.graph_objects as go
from option_project_x.apps.utils import make_option_chain_figure  # <-- shared helper

dash.register_page(__name__, path='/unusual', name='Unusual Volume Report')

default_db = 'options.db'

def get_unusual_report(db_path=default_db):
    conn = sqlite3.connect(db_path)
    df = pd.read_sql_query(
        """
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
        """,
        conn
    )
    conn.close()

    # Compute DTE (business days)
    df['expiration_date'] = pd.to_datetime(df['expiration_date'])
    today = np.datetime64(pd.Timestamp.today().normalize(), 'D')
    exp = df['expiration_date'].values.astype('datetime64[D]')
    df['DTE'] = np.busday_count(today, exp)

    # Format date for display
    df['expiration_date'] = df['expiration_date'].dt.strftime('%Y-%m-%d')

    return df

def layout():
    return html.Div([
        html.H2("Unusual Volume Report"),

        # Flex container: table on left, preview on right
        html.Div([
            # Left: search + table
            html.Div([
                dcc.Input(
                    id='ticker-search',
                    type='text',
                    value='',
                    placeholder='Filter by ticker…',
                    style={'marginBottom': '10px', 'width': '250px'}
                ),
                dash_table.DataTable(
                    id='unusual-table',
                    columns=[
                        {'name': 'Ticker',          'id': 'ticker'},
                        {'name': 'Expiry',          'id': 'expiration_date'},
                        {'name': 'Strike',          'id': 'strike'},
                        {'name': 'Volume',          'id': 'volume'},
                        {'name': 'OI',              'id': 'openInterest'},
                        {'name': 'DTE', 'id': 'DTE', 'type': 'numeric'},
                        {
                            'name': 'Total Spent',
                            'id': 'total_spent',
                            'type': 'numeric',
                            'format': Format(
                                symbol=Symbol.yes,
                                symbol_prefix='$',
                                group=Group.yes,
                                group_delimiter=',',
                                scheme=Scheme.fixed,
                                precision=2
                            )
                        },
                    ],
                    hidden_columns=['DTE'],
                    data=[],
                    page_size=20,
                    sort_action='native',
                    sort_mode='multi',
                    sort_by=[{'column_id': 'DTE', 'direction': 'asc'}],
                    style_table={
                        'width': '100%',
                        'maxHeight': '600px',   # show ~15 rows, then scroll
                        'overflowY': 'auto',
                        'overflowX': 'auto'
                    },
                    style_cell={
                        'textAlign': 'left',
                        'padding': '8px',
                        'fontSize': '14px',
                        'whiteSpace': 'normal',
                        'height': 'auto'
                    },
                    style_cell_conditional=[
                        {'if': {'column_id': 'ticker'},           'width': '40px'},
                        {'if': {'column_id': 'expiration_date'},  'width': '60px'},
                        {'if': {'column_id': 'strike'},           'width': '60px'},
                        {'if': {'column_id': 'volume'},           'width': '40px'},
                        {'if': {'column_id': 'openInterest'},     'width': '20px'},
                        {'if': {'column_id': 'total_spent'},      'width': '70px'},
                    ],
                    style_header={
                        'backgroundColor': 'lightgrey',
                        'fontWeight': 'bold',
                        'fontSize': '16px'
                    },
                    style_data_conditional=[
                        # Color CALL green, PUT red in Strike column
                        {
                            'if': {
                                'column_id': 'strike',
                                'filter_query': '{strike} contains "CALL"'
                            },
                            'color': 'green'
                        },
                        {
                            'if': {
                                'column_id': 'strike',
                                'filter_query': '{strike} contains "PUT"'
                            },
                            'color': 'red'
                        },
                        # DTE-based expiration_date formatting
                        {
                            'if': {
                                'filter_query': '{DTE} <= 3',
                                'column_id': 'expiration_date'
                            },
                            'backgroundColor': '#2f2ab8',
                            'color': 'white'
                        },
                        {
                            'if': {
                                'filter_query': '{DTE} > 3 && {DTE} <= 5',
                                'column_id': 'expiration_date'
                            },
                            'backgroundColor': '#423dba',
                            'color': 'white'
                        },
                        {
                            'if': {
                                'filter_query': '{DTE} > 5 && {DTE} <= 10',
                                'column_id': 'expiration_date'
                            },
                            'backgroundColor': '#5754ba',
                            'color': 'white'
                        },
                        {
                            'if': {
                                'filter_query': '{DTE} > 10 && {DTE} <= 20',
                                'column_id': 'expiration_date'
                            },
                            'backgroundColor': '#6765b8',
                            'color': 'white'
                        },
                        {
                            'if': {
                                'filter_query': '{DTE} > 20 && {DTE} <= 30',
                                'column_id': 'expiration_date'
                            },
                            'backgroundColor': '#7674b5',
                            'color': 'white'
                        },
                        {
                            'if': {
                                'filter_query': '{DTE} > 30 && {DTE} <= 40',
                                'column_id': 'expiration_date'
                            },
                            'backgroundColor': '#8b8ab5',
                            'color': 'white'
                        },
                        {
                            'if': {
                                'filter_query': '{DTE} > 40 && {DTE} <= 50',
                                'column_id': 'expiration_date'
                            },
                            'backgroundColor': '#9f9eb8',
                            'color': 'white'
                        },
                        {
                            'if': {
                                'filter_query': '{DTE} > 50 && {DTE} <= 60',
                                'column_id': 'expiration_date'
                            },
                            'backgroundColor': '#adadb8',
                            'color': 'black'
                        },
                        {
                            'if': {
                                'filter_query': '{DTE} > 60 && {DTE} <= 90',
                                'column_id': 'expiration_date'
                            },
                            'backgroundColor': '#dedee0',
                            'color': 'black'
                        },
                        {
                            'if': {'column_id': 'total_spent', 'filter_query': '{total_spent} > 500000'},
                            'backgroundColor': '#eefc86', 'color': 'black', 'fontWeight': 'bold'
                        },
                        {
                            'if': {'column_id': 'total_spent', 'filter_query': '{total_spent} > 800000'},
                            'backgroundColor': '#ecff5e', 'color': 'black', 'fontWeight': 'bold'
                        },
                        {
                            'if': {'column_id': 'total_spent', 'filter_query': '{total_spent} > 1000000'},
                            'backgroundColor': '#e1ff00', 'color': 'black', 'fontWeight': 'bold'
                        },
                    ],
                )
            ], style={'flex': '1', 'paddingRight': '20px'}),

            # Right: live preview graph
            html.Div([
                html.H3("Ticker Preview", style={'textAlign':'center'}),
                dcc.Graph(id='unusual-preview-graph', config={'displayModeBar': False})
            ], style={'flex': '1', 'paddingLeft': '20px'})
        ], style={'display': 'flex', 'alignItems': 'flex-start'}),

    ], style={'padding': '20px'})

# Populate & filter the table data
@dash.callback(
    Output('unusual-table', 'data'),
    Input('ticker-search', 'value')
)
def update_unusual_data(ticker_search):
    df = get_unusual_report()
    df = df[df['DTE'] >= 2].sort_values('DTE', ascending=True)
    df['strike'] = df.apply(lambda r: f"${r['strike']} {r['side'].upper()}", axis=1)
    if ticker_search:
        term = ticker_search.strip().upper()
        df = df[df['ticker'].str.upper().str.contains(term)]
    return df.to_dict('records')




# ——— New callback: preview on row-click —————
@dash.callback(
    Output('unusual-preview-graph', 'figure'),
    Input('unusual-table', 'active_cell'),
    State('unusual-table', 'data'),
    Input('unusual-table', 'page_current'),
    State('unusual-table', 'page_size'),
    prevent_initial_call=True
)
def preview_unusual(active_cell, rows, page_current, page_size):
    if not active_cell:
        return dash.no_update
      # Dash may give us None before pagination is fully initialized:
    page_current = page_current or 0
    page_size = page_size or 20  # match your table's page_size

      # now compute the absolute index
    abs_idx = page_current * page_size + active_cell['row']
    symbol = rows[abs_idx]['ticker']

    return make_option_chain_figure(symbol, show_unusual=True)

