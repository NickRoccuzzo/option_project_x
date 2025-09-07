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
    Also:
      - normalizes 'structure' (BULLISH/BEARISH) for reliable styling
      - computes a dense rank (1..N) over final_score and exposes 'final_rank' like '1/N'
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
        df["final_rank"] = ranks.astype(str) + f"/{total_n}"
    else:
        df["final_rank"] = ""

    return df


layout = html.Div([
    # Enhanced explanatory text with better styling
    html.P(
        "C:P Ranks closer to '1' are more ideal and dependable plays. Not all tickers pass the threshold",
        style={
            "fontSize": "12px",
            "fontStyle": "italic",
            "marginBottom": "15px",
            "color": ThemeColors.TEXT_PRIMARY,
            "textAlign": "center",
            "padding": "10px",
            "backgroundColor": "rgba(52, 152, 219, 0.1)",
            "borderRadius": "6px",
            "border": "1px solid rgba(52, 152, 219, 0.2)"
        }
    ),

    html.Div([
        # Left panel: filters + table
        html.Div([
            # Enhanced monthly filter with dark theme styling
            html.Div([
                html.Div([
                    html.Span("Quick Month Filter:", style={
                        "fontSize": "13px",
                        "fontWeight": "bold",
                        "color": "white",
                        "marginBottom": "8px",
                        "display": "block"
                    }),
                    html.Button("Clear All", id="ms-clear-months", n_clicks=0, style={
                        "fontSize": "11px",
                        "padding": "4px 8px",
                        "marginBottom": "8px",
                        "backgroundColor": "#495057",
                        "color": "white",
                        "border": "1px solid #6c757d",
                        "borderRadius": "4px",
                        "cursor": "pointer",
                        "float": "right"
                    })
                ]),
                dcc.Checklist(
                    id="ms-month-checklist",
                    options=[],  # populated by callback
                    value=[],    # none selected = show all
                    inline=True,
                    inputStyle={
                        "marginRight": "8px",
                        "accentColor": "#28a745"  # Green checkboxes to match theme
                    },
                    style={
                        "display": "flex",
                        "flexWrap": "wrap",
                        "gap": "12px",
                        "fontSize": "12px",
                        "color": "white",
                        "paddingTop": "10px",
                        "clear": "both"
                    }
                )
            ], style={
                "backgroundColor": "#343a40",  # Dark grey background
                "padding": "15px",
                "borderRadius": "8px",
                "marginBottom": "15px",
                "border": "1px solid #495057"
            }),

            # Enhanced search input
            dcc.Input(
                id="ms-search",
                type="text",
                value="",
                placeholder="Search by ticker (AAPL, MSFT...)",
                style={
                    "marginBottom": "15px",
                    "width": "100%",
                    "maxWidth": "300px",
                    "padding": "8px 12px",
                    "borderRadius": "6px",
                    "border": "1px solid #495057",
                    "backgroundColor": "#495057",
                    "color": "white",
                    "fontSize": "13px"
                }
            ),

            # Enhanced DataTable with correct conditional rule order
            dash_table.DataTable(
                id="ms-table",
                columns=[
                    {"name": "Ticker", "id": "symbol"},
                    {"name": "Expiry", "id": "expiration_date"},
                    {"name": "Type", "id": "structure"},
                    {"name": "% Diff", "id": "pct_diff"},
                    {"name": "Avg OI", "id": "avg_oi"},
                    {"name": "DTE", "id": "days_to_expiry"},
                    {"name": "C:P Rank", "id": "pairedness"},
                    # Keep final_score present but hidden (so style/filter can use it)
                    {"name": "Final Score", "id": "final_score"},
                    # New visible rank column
                    {"name": "Rank", "id": "final_rank"},
                ],
                data=[],
                page_size=20,
                sort_action="native",
                hidden_columns=["pct_diff", "avg_oi", "days_to_expiry", "final_score"],
                style_table=TABLE_STYLE_TABLE,
                style_cell={
                    **TABLE_STYLE_CELL,
                    "minWidth": "80px",
                    "width": "80px",
                    "maxWidth": "90px",
                    "textAlign": "center",
                },
                style_header=TABLE_STYLE_HEADER,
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
            style={"flex": "1", "paddingRight": "20px"}),

        # Right panel: enhanced preview
        html.Div([
            html.H3("Ticker Preview", style={
                "textAlign": "center",
                "color": ThemeColors.TEXT_PRIMARY,
                "marginBottom": "15px"
            }),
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
# Enhanced callback: Build month flag options with counts and clear functionality
# ------------------------------------------------------------------------------
@dash.callback(
    [Output("ms-month-checklist", "options"),
     Output("ms-month-checklist", "value")],
    [Input("ms-search", "value"),
     Input("ms-clear-months", "n_clicks")],
    State("ms-month-checklist", "value")
)
def populate_month_flags(search_value, clear_clicks, selected_months):
    from dash import callback_context
    ctx = callback_context

    df = load_market_structure()
    if search_value:
        term = (search_value or "").strip().upper()
        df = df[df["symbol"].str.upper().str.contains(term)]

    # expiration_date is YYYY-MM-DD string; derive YYYY-MM
    df["expiry_month"] = df["expiration_date"].str[:7]
    months = sorted(df["expiry_month"].unique())

    # Show count of plays per month for better UX
    options = [{"label": f"{m} ({len(df[df['expiry_month'] == m])})", "value": m} for m in months]

    # Clear selection if clear button was clicked
    if ctx.triggered and ctx.triggered[0]["prop_id"] == "ms-clear-months.n_clicks":
        selected = []
    else:
        # keep only months that still exist after search filtering
        selected = [m for m in (selected_months or []) if m in months]

    return options, selected


# ------------------------------------------------------------------------------
# Callback: Populate & filter the market-structure table
# ------------------------------------------------------------------------------
@dash.callback(
    Output("ms-table", "data"),
    [Input("ms-search", "value"),
     Input("ms-month-checklist", "value")]
)
def update_ms_data(search_value, selected_months):
    """
    Load and filter the market structure DataFrame with enhanced sorting.
    """
    df = load_market_structure()

    if search_value:
        term = (search_value or "").strip().upper()
        df = df[df["symbol"].str.upper().str.contains(term)]

    if selected_months:
        df["expiry_month"] = df["expiration_date"].str[:7]
        df = df[df["expiry_month"].isin(selected_months)]
        df = df.drop(columns=["expiry_month"], errors="ignore")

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
    page_size = page_size or 20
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
