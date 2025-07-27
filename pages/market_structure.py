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

dash.register_page(__name__, path="/market-structure", name="Top Plays")

SQLITE_DB_PATH = "options.db"

def load_market_structure():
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
        ORDER BY final_score DESC
        """,
        conn,
        parse_dates=["expiration_date"]
    )
    conn.close()
    # Format expiration_date as YYYY‑MM‑DD
    df["expiration_date"] = df["expiration_date"].dt.strftime("%Y-%m-%d")
    return df

layout = html.Div([
    html.P(
            "* The closer C:P Rank is to '1', generally, the more reliable the play",
            style={
                "fontSize": "13px",  # make it smaller
                "fontStyle": "italic",  # italicize
                "marginBottom": "8px",  # give a bit of breathing room
                "color": ThemeColors.TEXT_PRIMARY
            }
        ),
    html.Div([
        # Left panel: the table
        html.Div(
            dash_table.DataTable(
                id="ms-table",
                columns=[
                    {"name": "Ticker",      "id": "symbol"},
                    {"name": "Expiry",      "id": "expiration_date"},
                    {"name": "Type",        "id": "structure"},
                    {"name": "% Diff",      "id": "pct_diff"},
                    {"name": "Avg OI",      "id": "avg_oi"},
                    {"name": "DTE",         "id": "days_to_expiry"},
                    {"name": "C:P Rank",  "id": "pairedness"},
                    {"name": "Final Score", "id": "final_score"},
                ],
                data=load_market_structure().to_dict("records"),
                sort_action="native",
                filter_action="native",
                hidden_columns=["pct_diff", "avg_oi", "days_to_expiry"],
                # ← add this block ↓
                style_table=TABLE_STYLE_TABLE,
                style_cell={
                    **TABLE_STYLE_CELL,  # preserve your existing base styles
                    "minWidth": "80px",
                    "width": "80px",
                    "maxWidth": "90px",
                    "textAlign": "center",  # optional: center all cells
                },
                style_header=TABLE_STYLE_HEADER,
                style_data_conditional=TABLE_STYLE_DATA_CONDITIONAL
            ),
            className="panel",
            style={"flex": "1", "paddingRight": "20px"}
        ),

        # Right panel: the preview graph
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


@dash.callback(
    Output("ms-preview-graph", "figure"),
    Input("ms-table", "active_cell"),
    State("ms-table", "data"),
    State("ms-table", "page_current"),
    State("ms-table", "page_size"),
    prevent_initial_call=True
)
def update_preview(active_cell, rows, page_current, page_size):
    if not active_cell:
        return placeholder_fig("Select a ticker on the left")

    # pagination guard
    page_current = page_current or 0
    page_size = page_size or 20

    # absolute index
    abs_idx = page_current * page_size + active_cell["row"]
    symbol = rows[abs_idx]["symbol"]

    return make_option_chain_figure(symbol, show_unusual=True)