# File: option_project_x/pages/market_structure.py

import sqlite3
import pandas as pd
import dash
from dash import html, dcc, dash_table, Input, Output, State
import plotly.graph_objects as go

from option_project_x.themes.app_theme import (
    TABLE_STYLE_CELL,
    TABLE_STYLE_HEADER,
    TABLE_STYLE_DATA_CONDITIONAL,
    TABLE_STYLE_TABLE,
    placeholder_fig,
    ThemeColors
)
from option_project_x.scripts.utils import make_option_chain_figure

# register this page with Dash
dash.register_page(__name__, path="/market-structure", name="Top Plays")

# path to our SQLite database
SQLITE_DB_PATH = "options.db"


def load_market_structure():
    """
    Query the market_structure_report table and return a DataFrame
    with formatted dates and sorted by final_score descending.
    """
    conn = sqlite3.connect(SQLITE_DB_PATH)
    df = pd.read_sql_query(
        """
        SELECT
          ticker           AS symbol,
          expiration_date,
          structure,
          pct_diff,
          avg_oi,
          days_to_expiry,
          pairedness,
          final_score
        FROM market_structure_report
        ORDER BY pairedness DESC, final_score DESC
        """,
        conn,
        parse_dates=["expiration_date"]
    )
    conn.close()

    # Format expiration_date as YYYY-MM-DD for display
    df["expiration_date"] = df["expiration_date"].dt.strftime("%Y-%m-%d")
    return df


layout = html.Div([
    # explanatory text
    html.P(
        "C:P Ranks closer to '1' are more ideal and dependable plays.  Not all tickers pass the threshold",
        style={
            "fontSize": "11px",
            "fontStyle": "italic",
            "marginBottom": "3px",
            "color": ThemeColors.TEXT_PRIMARY
        }
    ),

    html.Div([
        # Left panel: search input + table
        html.Div([
            dcc.Input(
                id="ms-search",
                type="text",
                value="",
                placeholder="Search by ticker (AAPL, MSFT ...)",
                style={"marginBottom": "10px", "width": "250px"}
            ),
            dash_table.DataTable(
                id="ms-table",
                columns=[
                    {"name": "Ticker",      "id": "symbol"},
                    {"name": "Expiry",      "id": "expiration_date"},
                    {"name": "Type",        "id": "structure"},
                    {"name": "% Diff",      "id": "pct_diff"},
                    {"name": "Avg OI",      "id": "avg_oi"},
                    {"name": "DTE",         "id": "days_to_expiry"},
                    {"name": "C:P Rank",    "id": "pairedness"},
                    {"name": "Final Score", "id": "final_score"},
                ],
                data=[],                 # will be populated via callback
                page_size=20,
                sort_action="native",
                # remove the built-in filter row
                hidden_columns=["pct_diff", "avg_oi", "days_to_expiry"],
                style_table=TABLE_STYLE_TABLE,
                style_cell={
                    **TABLE_STYLE_CELL,
                    "minWidth": "80px",
                    "width":    "80px",
                    "maxWidth": "90px",
                    "textAlign": "center",
                },
                style_header=TABLE_STYLE_HEADER,
                style_data_conditional=TABLE_STYLE_DATA_CONDITIONAL
            )
        ],
        className="panel",
        style={"flex": "1", "paddingRight": "20px"}),

        # Right panel: preview graph
        html.Div([
            html.H3("Ticker Preview", style={"textAlign": "center"}),
            dcc.Graph(
                id="ms-preview-graph",
                figure=placeholder_fig("Select a ticker on the left"),
                config={"displayModeBar": False}
            )
        ],
        className="panel",
        style={"flex": "1", "paddingLeft": "20px"})
    ],
    style={
        "display": "flex",
        "flexDirection": "row",
        "alignItems": "flex-start",
        "marginTop": "20px"
    }),

], style={"padding": "20px"})


# ------------------------------------------------------------------------------
# CALLBACK: Populate & filter the market-structure table
# ------------------------------------------------------------------------------
@dash.callback(
    Output("ms-table", "data"),
    Input("ms-search", "value")
)
def update_ms_data(search_value):
    """
    Load the full market structure DataFrame, then filter
    by the search_value (case-insensitive) if provided.
    """
    df = load_market_structure()
    if search_value:
        term = search_value.strip().upper()
        df = df[df["symbol"].str.upper().str.contains(term)]
    return df.to_dict("records")


# ------------------------------------------------------------------------------
# CALLBACK: Preview graph on row click or after filtering
# ------------------------------------------------------------------------------
@dash.callback(
    Output("ms-preview-graph", "figure"),
    Input("ms-table", "active_cell"),
    Input("ms-table", "data"),  # also trigger when table data changes
    State("ms-table", "page_current"),
    State("ms-table", "page_size"),
    prevent_initial_call=True
)
def update_preview(active_cell, rows, page_current, page_size):
    """
    Update the preview graph when a row is clicked or after filtering.
    Always uses the current rows and active_cell to pick the symbol.
    """
    if not active_cell:
        return placeholder_fig("Select a ticker on the left")

    page_current = page_current or 0
    page_size = page_size or 20
    abs_idx = page_current * page_size + active_cell["row"]
    symbol = rows[abs_idx]["symbol"]

    return make_option_chain_figure(symbol, show_unusual=True)
