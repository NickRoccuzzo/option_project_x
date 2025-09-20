import sqlite3
import pandas as pd
import dash
from dash import html, dcc, dash_table, Input, Output, State
import plotly.graph_objects as go
from datetime import datetime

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


def format_month_display(yyyy_mm):
    """
    Convert YYYY-MM format to readable month name format.
    Example: "2026-03" -> "Mar 2026", "2027-09" -> "Sep 2027"
    """
    try:
        year, month = yyyy_mm.split('-')
        month_names = {
            '01': 'Jan', '02': 'Feb', '03': 'Mar', '04': 'Apr',
            '05': 'May', '06': 'Jun', '07': 'Jul', '08': 'Aug',
            '09': 'Sep', '10': 'Oct', '11': 'Nov', '12': 'Dec'
        }
        return f"{month_names.get(month, month)} {year}"
    except:
        return yyyy_mm  # fallback to original if parsing fails


def load_market_structure():
    """
    Query the market_structure_report table and return a DataFrame
    with formatted dates and sorted by rank (1, 2, 3, etc.).
    Also:
      - normalizes 'structure' (BULLISH/BEARISH) for reliable styling
      - computes a dense rank (1..N) over final_score and exposes 'final_rank' like '1/N'
      - adds 'rank_numeric' for proper sorting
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
        ORDER BY final_score DESC
        """,
        conn,
        parse_dates=["expiration_date"]
    )
    conn.close()

    # Format expiration_date as YYYY-MM-DD for display
    df["expiration_date"] = df["expiration_date"].dt.strftime("%Y-%m-%d")

    # Normalize to ensure filter_query matches (e.g., "BULLISH"/"BEARISH")
    if "structure" in df.columns:
        df["structure"] = (
            df["structure"]
            .astype(str)
            .str.strip()
            .str.upper()
        )

    # Compute global dense rank on final_score (highest score = rank 1)
    total_n = len(df)
    if total_n:
        ranks = df["final_score"].rank(ascending=False, method="dense").astype(int)
        df["rank_numeric"] = ranks  # Add numeric rank for sorting
        df["final_rank"] = ranks.astype(str) + f"/{total_n}"
    else:
        df["rank_numeric"] = 0
        df["final_rank"] = ""

    # Sort by numeric rank instead of pairedness
    df = df.sort_values("rank_numeric")

    return df


layout = html.Div([
    # More compact explanatory text
    html.P(
        "C:P Ranks closer to '1' are more ideal and dependable plays. Not all tickers pass the threshold",
        style={
            "fontSize": "11px",
            "fontStyle": "italic",
            "marginBottom": "10px",
            "color": ThemeColors.TEXT_PRIMARY,
            "textAlign": "center",
            "padding": "6px 10px",
            "backgroundColor": "rgba(52, 152, 219, 0.1)",
            "borderRadius": "4px",
            "border": "1px solid rgba(52, 152, 219, 0.2)"
        }
    ),

    html.Div([
        # Left panel: filters + table
        html.Div([
            # Compact filter controls in a single row
            html.Div([
                # Month filter dropdown (left side)
                html.Div([
                    html.Span("Month:", style={
                        "fontSize": "11px",
                        "fontWeight": "bold",
                        "color": "white",
                        "marginRight": "6px",
                        "lineHeight": "28px"  # Align with dropdown height
                    }),
                    dcc.Dropdown(
                        id="ms-month-dropdown",
                        options=[],  # populated by callback
                        value=None,  # None = show all months
                        placeholder="All Months",
                        clearable=True,
                        style={
                            "width": "140px",
                            "fontSize": "11px",
                            "minHeight": "28px"
                        },
                        className="compact-dropdown"
                    )
                ], style={
                    "display": "flex",
                    "alignItems": "center",
                    "marginRight": "15px"
                }),

                # Search input (right side)
                html.Div([
                    html.Span("Search:", style={
                        "fontSize": "11px",
                        "fontWeight": "bold",
                        "color": "white",
                        "marginRight": "6px",
                        "lineHeight": "28px"
                    }),
                    dcc.Input(
                        id="ms-search",
                        type="text",
                        value="",
                        placeholder="Ticker...",
                        style={
                            "width": "120px",
                            "padding": "4px 8px",
                            "borderRadius": "4px",
                            "border": "1px solid #495057",
                            "backgroundColor": "#495057",
                            "color": "white",
                            "fontSize": "11px",
                            "height": "28px"
                        }
                    )
                ], style={
                    "display": "flex",
                    "alignItems": "center"
                })
            ], style={
                "display": "flex",
                "alignItems": "center",
                "backgroundColor": "#343a40",
                "padding": "8px 12px",
                "borderRadius": "4px",
                "marginBottom": "10px",
                "border": "1px solid #495057"
            }),

            # Much more compact DataTable with optimized column widths
            dash_table.DataTable(
                id="ms-table",
                columns=[
                    {"name": "Ticker", "id": "symbol"},
                    {"name": "Expiry", "id": "expiration_date"},
                    {"name": "Type", "id": "structure"},
                    {"name": "% Diff", "id": "pct_diff"},
                    {"name": "Avg OI", "id": "avg_oi"},
                    {"name": "DTE", "id": "days_to_expiry"},
                    {"name": "C:P", "id": "pairedness"},  # Shortened header
                    {"name": "Score", "id": "final_score"},  # Shortened header
                    {"name": "Rank", "id": "final_rank"},
                ],
                data=[],
                page_size=25,  # Show more rows in same space
                sort_action="native",
                hidden_columns=["pct_diff", "avg_oi", "days_to_expiry", "final_score", "rank_numeric"],
                style_table={
                    **TABLE_STYLE_TABLE,
                    "fontSize": "11px"  # Smaller font
                },
                style_cell={
                    **TABLE_STYLE_CELL,
                    "fontSize": "11px",
                    "padding": "4px 6px",  # Reduced padding
                    "textAlign": "center",
                    "height": "28px",  # Compact row height
                    "lineHeight": "1.2"
                },
                # Optimized column widths for compact display
                style_cell_conditional=[
                    {"if": {"column_id": "symbol"}, "width": "60px", "maxWidth": "60px"},
                    {"if": {"column_id": "expiration_date"}, "width": "85px", "maxWidth": "85px", "fontSize": "10px"},
                    {"if": {"column_id": "structure"}, "width": "65px", "maxWidth": "65px"},
                    {"if": {"column_id": "pairedness"}, "width": "45px", "maxWidth": "45px"},  # Very compact for x.xx
                    {"if": {"column_id": "final_rank"}, "width": "50px", "maxWidth": "50px", "fontSize": "10px"},
                ],
                style_header={
                    **TABLE_STYLE_HEADER,
                    "fontSize": "10px",
                    "padding": "4px 6px",
                    "height": "25px",
                    "fontWeight": "bold"
                },
                # ORDER MATTERS:
                style_data_conditional=[
                    # 1) Active/Selected states — non-destructive (no background)
                    {
                        "if": {"state": "active"},
                        "border": "1px solid #8A2BE2",
                        "outline": "none",
                        "backgroundColor": "transparent",
                    },
                    {
                        "if": {"state": "selected"},
                        "border": "1px solid #8A2BE2",
                        "outline": "none",
                        "backgroundColor": "transparent",
                    },

                    # 2) Row highlights FIRST (so cell colors can override later)
                    {
                        "if": {"filter_query": "{final_score} > 8"},
                        "backgroundColor": "rgba(40, 167, 69, 0.1)",
                        "color": "black",
                    },
                    {
                        "if": {"filter_query": "{pairedness} < 1.2"},
                        "backgroundColor": "rgba(255, 193, 7, 0.1)",
                        "color": "black",
                    },

                    # 3) Reset inheritance for the 'structure' column so row-level rules don't bleed through
                    {
                        "if": {"column_id": "structure"},
                        "backgroundColor": "transparent",
                        "color": "inherit"
                    },

                    # 4) Theme-provided BULLISH/BEARISH rules (green/red) — LAST so they win
                    *TABLE_STYLE_DATA_CONDITIONAL,
                ]
            )
        ],
            className="panel",
            style={"flex": "1", "paddingRight": "15px"}),  # Reduced padding

        # Right panel: preview (slightly more compact)
        html.Div([
            html.H3("Preview", style={  # Shorter title
                "textAlign": "center",
                "color": ThemeColors.TEXT_PRIMARY,
                "marginBottom": "10px",
                "fontSize": "16px"  # Smaller heading
            }),
            dcc.Graph(
                id="ms-preview-graph",
                figure=placeholder_fig("Select a ticker on the left"),
                config={"displayModeBar": False}
            )
        ],
            className="panel",
            style={"flex": "1", "paddingLeft": "15px"})  # Reduced padding
    ],
        style={
            "display": "flex",
            "flexDirection": "row",
            "alignItems": "flex-start",
            "marginTop": "15px"  # Reduced margin
        }),

], style={"padding": "15px"})  # Reduced overall padding


# ------------------------------------------------------------------------------
# Enhanced callback: Build month dropdown options with readable names and counts
# ------------------------------------------------------------------------------
@dash.callback(
    Output("ms-month-dropdown", "options"),
    Input("ms-search", "value")
)
def populate_month_dropdown(search_value):
    """
    Create dropdown options with readable month names and counts.
    Format: "Mar 2026 (15)" where 15 is the count of entries for that month.
    """
    df = load_market_structure()
    if search_value:
        term = (search_value or "").strip().upper()
        df = df[df["symbol"].str.upper().str.contains(term)]

    # expiration_date is YYYY-MM-DD string; derive YYYY-MM
    df["expiry_month"] = df["expiration_date"].str[:7]
    months = sorted(df["expiry_month"].unique())

    # Create options with readable month names and counts
    options = []
    for month in months:
        count = len(df[df['expiry_month'] == month])
        readable_month = format_month_display(month)
        options.append({
            "label": f"{readable_month} ({count})",
            "value": month
        })

    return options


# ------------------------------------------------------------------------------
# Callback: Populate & filter the market-structure table
# ------------------------------------------------------------------------------
@dash.callback(
    Output("ms-table", "data"),
    [Input("ms-search", "value"),
     Input("ms-month-dropdown", "value")]
)
def update_ms_data(search_value, selected_month):
    """
    Load and filter the market structure DataFrame, maintaining rank-based sorting.
    """
    df = load_market_structure()

    if search_value:
        term = (search_value or "").strip().upper()
        df = df[df["symbol"].str.upper().str.contains(term)]

    if selected_month:
        df["expiry_month"] = df["expiration_date"].str[:7]
        df = df[df["expiry_month"] == selected_month]
        df = df.drop(columns=["expiry_month"], errors="ignore")

    # Always sort by rank_numeric to maintain proper ranking order
    df = df.sort_values("rank_numeric")

    return df.to_dict("records")


# ------------------------------------------------------------------------------
# Enhanced Callback: Preview graph on row click with expiration highlighting
# ------------------------------------------------------------------------------
@dash.callback(
    Output("ms-preview-graph", "figure"),
    [Input("ms-table", "active_cell"),
     Input("ms-table", "data")],
    [State("ms-table", "page_current"),
     State("ms-table", "page_size")],
    prevent_initial_call=True
)
def update_preview(active_cell, rows, page_current, page_size):
    """
    Update the preview graph when a row is clicked, highlighting the selected expiration date.
    Ensures the figure always re-autoscales to fit the new data.
    """
    if not active_cell or not rows:
        return placeholder_fig("Select a ticker on the left")

    page_current = page_current or 0
    page_size = page_size or 25  # Updated to match new page_size

    abs_idx = page_current * page_size + active_cell.get("row", 0)

    if abs_idx < 0 or abs_idx >= len(rows):
        return placeholder_fig("Select a ticker on the left")

    row_data = rows[abs_idx]
    symbol = row_data.get("symbol")
    expiration_date = row_data.get("expiration_date")  # YYYY-MM-DD
    highlight_structure = (row_data.get("structure") or "").strip().upper()

    if not symbol:
        return placeholder_fig("Select a ticker on the left")

    # Build the figure (structure-aware shading)
    fig = make_option_chain_figure(
        symbol=symbol,
        show_unusual=True,
        highlight_expiry=expiration_date,
        highlight_structure=highlight_structure
    )

    # --- Force fresh autoscale (prevents "sticky" zoom) ---
    fig.update_layout(uirevision=None, autosize=True)
    fig.update_xaxes(autorange=True)
    fig.update_yaxes(autorange=True)
    fig.update_layout(yaxis2=dict(autorange=True))

    return fig