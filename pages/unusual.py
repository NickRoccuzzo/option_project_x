# File: option_project_x/pages/unusual.py



import dash

import sqlite3

import pandas as pd

import numpy as np



from dash import html, dcc, Input, Output, State, no_update

from dash import dash_table

from dash.dash_table.Format import Format, Group, Scheme, Symbol



import plotly.graph_objects as go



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

        html.P(

            "* Prioritize further out expirations, closer to the money, always check the charts",

            style={

                "fontSize": "11px",  # make it smaller

                "fontStyle": "italic",  # italicize

                "marginBottom": "8px",  # give a bit of breathing room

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

                    placeholder='Filter by tickerâ€¦',

                    style={'marginBottom': '10px', 'width': '250px'}

                ),

                dash_table.DataTable(

                    id='unusual-table',

                    columns=[

                        {'name': 'Ticker',         'id': 'ticker'},

                        {'name': 'Expiry',         'id': 'expiration_date'},

                        {'name': 'Strike',         'id': 'strike'},

                        {'name': 'Volume',         'id': 'volume'},

                        {'name': 'OI',             'id': 'openInterest'},

                        {'name': 'DTE',            'id': 'DTE', 'type': 'numeric'},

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

                    style_table=UNUSUAL_STYLE_TABLE,

                    style_cell=UNUSUAL_STYLE_CELL,

                    style_cell_conditional=UNUSUAL_STYLE_CELL_CONDITIONAL,

                    style_header=UNUSUAL_STYLE_HEADER,

                    style_data_conditional=UNUSUAL_STYLE_DATA_CONDITIONAL

                )

            ],

            className="panel",

            style={'flex': '1', 'paddingRight': '20px'}),



            # Right panel: preview graph

            html.Div([

                html.H3("Ticker Preview", style={'textAlign':'center'}),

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

    df = df[df['DTE'] >= 2].sort_values('DTE', ascending=True)

    df['strike'] = df.apply(lambda r: f"${r['strike']} {r['side'].upper()}", axis=1)

    if ticker_search:

        term = ticker_search.strip().upper()

        df = df[df['ticker'].str.upper().str.contains(term)]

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

    if not active_cell:

        return placeholder_fig("Pick a row to see the chain")

    page_current = page_current or 0

    page_size = page_size or 20

    abs_idx = page_current * page_size + active_cell['row']

    symbol = rows[abs_idx]['ticker']

    return make_option_chain_figure(symbol, show_unusual=True)
