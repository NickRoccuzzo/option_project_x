"""
Top Plays page - displays ranked tickers based on market structure analysis.
Shows call/put positioning with preview charts and filtering capabilities.
"""

import logging
from pathlib import Path

import dash
import pandas as pd
import sqlite3
from dash import html, dcc, dash_table, Input, Output, State

from option_project_x.themes.app_theme import (
    TABLE_STYLE_CELL,
    TABLE_STYLE_HEADER,
    TABLE_STYLE_DATA_CONDITIONAL,
    TABLE_STYLE_TABLE,
    placeholder_fig,
    ThemeColors
)
from option_project_x.scripts.utils import make_option_chain_figure

# Configure logging
logger = logging.getLogger(__name__)

# Register page
dash.register_page(__name__, path="/market-structure", name="Top Plays")

# Use Path for cross-platform compatibility
SQLITE_DB_PATH = Path("options.db")

# Month abbreviations
MONTH_NAMES = {
    '01': 'Jan', '02': 'Feb', '03': 'Mar', '04': 'Apr',
    '05': 'May', '06': 'Jun', '07': 'Jul', '08': 'Aug',
    '09': 'Sep', '10': 'Oct', '11': 'Nov', '12': 'Dec'
}


def format_month_display(yyyy_mm: str) -> str:
    """
    Convert YYYY-MM format to readable month name format.

    Args:
        yyyy_mm: Date string in YYYY-MM format

    Returns:
        Formatted string like "Mar 2026" or original if parsing fails

    Examples:
        >>> format_month_display("2026-03")
        'Mar 2026'
    """
    try:
        year, month = yyyy_mm.split('-')
        return f"{MONTH_NAMES.get(month, month)} {year}"
    except (ValueError, AttributeError):
        return str(yyyy_mm)


def load_market_structure() -> pd.DataFrame:
    """
    Load market structure data from database.
    Filters out near-term expirations (< 30 days) and low-liquidity pairings.

    Returns:
        DataFrame with formatted dates, normalized structure values,
        and computed ranks. Returns empty DataFrame if database unavailable.
    """
    if not SQLITE_DB_PATH.exists():
        logger.warning(f"Database not found at {SQLITE_DB_PATH}")
        return pd.DataFrame()

    # Minimum days to expiration for top plays
    MIN_DTE_FOR_TOP_PLAYS = 30
    # Minimum OI on either call or put side for valid pairing
    MIN_SIDE_OI = 15000

    try:
        with sqlite3.connect(str(SQLITE_DB_PATH)) as conn:
            df = pd.read_sql_query(
                f"""
                SELECT
                  ms.ticker           AS symbol,
                  ms.expiration_date,
                  ms.structure,
                  ms.pct_diff,
                  ms.avg_oi,
                  ms.days_to_expiry,
                  ms.pairedness,
                  ms.final_score,
                  oc.call_OI_sum,
                  oc.put_OI_sum
                FROM market_structure_report ms
                LEFT JOIN option_chain oc 
                  ON ms.ticker = oc.ticker 
                  AND ms.expiration_date = oc.expiration_date
                WHERE ms.days_to_expiry >= {MIN_DTE_FOR_TOP_PLAYS}
                  AND (oc.call_OI_sum >= {MIN_SIDE_OI} OR oc.put_OI_sum >= {MIN_SIDE_OI})
                ORDER BY ms.final_score DESC
                """,
                conn,
                parse_dates=["expiration_date"]
            )
    except Exception as e:
        logger.error(f"Failed to load market structure data: {e}")
        return pd.DataFrame()

    if df.empty:
        return df

    # Format dates
    df["expiration_date"] = df["expiration_date"].dt.strftime("%Y-%m-%d")

    # Normalize structure column for consistent filtering
    df["structure"] = (
        df["structure"]
        .astype(str)
        .str.strip()
        .str.upper()
    )

    # Compute ranks
    total_n = len(df)
    if total_n > 0:
        ranks = df["final_score"].rank(ascending=False, method="dense").astype(int)
        df["rank_numeric"] = ranks
        df["final_rank"] = ranks.astype(str) + f"/{total_n}"
    else:
        df["rank_numeric"] = 0
        df["final_rank"] = ""

    # Drop the OI columns (we don't need to display them)
    df = df.drop(columns=["call_OI_sum", "put_OI_sum"], errors="ignore")

    # Sort by rank
    df = df.sort_values("rank_numeric")

    return df


def get_month_options(df: pd.DataFrame, search_term: str = "") -> list:
    """
    Generate dropdown options for month filtering with counts.

    Args:
        df: Market structure DataFrame
        search_term: Optional search term to filter tickers

    Returns:
        List of dicts with 'label' and 'value' keys for dropdown
    """
    if df.empty:
        return []

    # Apply search filter if provided
    if search_term:
        term = search_term.strip().upper()
        df = df[df["symbol"].str.upper().str.contains(term, na=False)]

    # Extract YYYY-MM from expiration dates
    df["expiry_month"] = df["expiration_date"].str[:7]
    months = sorted(df["expiry_month"].dropna().unique())

    # Build options with readable names and counts
    options = []
    for month in months:
        count = len(df[df['expiry_month'] == month])
        readable_month = format_month_display(month)
        options.append({
            "label": f"{readable_month} ({count})",
            "value": month
        })

    return options


def filter_data(df: pd.DataFrame, search_term: str = "", selected_month: str = "") -> pd.DataFrame:
    """
    Apply search and month filters to DataFrame.

    Args:
        df: Market structure DataFrame
        search_term: Ticker search string
        selected_month: Month filter in YYYY-MM format

    Returns:
        Filtered DataFrame sorted by rank
    """
    if df.empty:
        return df

    # Search filter
    if search_term:
        term = search_term.strip().upper()
        df = df[df["symbol"].str.upper().str.contains(term, na=False)]

    # Month filter
    if selected_month:
        df["expiry_month"] = df["expiration_date"].str[:7]
        df = df[df["expiry_month"] == selected_month]
        df = df.drop(columns=["expiry_month"], errors="ignore")

    # Always sort by rank
    return df.sort_values("rank_numeric")


layout = html.Div([
    # Info banner
    html.P(
        "Follow the Top 25 Plays",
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
            # Filter controls
            html.Div([
                # Month filter
                html.Div([
                    html.Span("Month:", style={
                        "fontSize": "11px",
                        "fontWeight": "bold",
                        "color": "white",
                        "marginRight": "6px",
                        "lineHeight": "28px"
                    }),
                    dcc.Dropdown(
                        id="ms-month-dropdown",
                        options=[],
                        value=None,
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

                # Search input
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
                        debounce=True,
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

            # Data table
            dash_table.DataTable(
                id="ms-table",
                columns=[
                    {"name": "Ticker", "id": "symbol"},
                    {"name": "Expiry", "id": "expiration_date"},
                    {"name": "Type", "id": "structure"},
                    {"name": "% Diff", "id": "pct_diff"},
                    {"name": "Avg OI", "id": "avg_oi"},
                    {"name": "DTE", "id": "days_to_expiry"},
                    {"name": "C:P", "id": "pairedness"},
                    {"name": "Score", "id": "final_score"},
                    {"name": "Rank", "id": "final_rank"},
                ],
                data=[],
                page_size=25,
                sort_action="native",
                hidden_columns=["pct_diff", "avg_oi", "days_to_expiry", "final_score", "rank_numeric"],
                style_table={
                    **TABLE_STYLE_TABLE,
                    "fontSize": "11px"
                },
                style_cell={
                    **TABLE_STYLE_CELL,
                    "fontSize": "11px",
                    "padding": "4px 6px",
                    "textAlign": "center",
                    "height": "28px",
                    "lineHeight": "1.2",
                    "color": "#ffffff",  # White text for all cells
                    "backgroundColor": "transparent"
                },
                style_cell_conditional=[
                    {"if": {"column_id": "symbol"}, "width": "60px", "maxWidth": "60px"},
                    {"if": {"column_id": "expiration_date"}, "width": "85px", "maxWidth": "85px", "fontSize": "10px"},
                    {"if": {"column_id": "structure"}, "width": "65px", "maxWidth": "65px"},
                    {"if": {"column_id": "pairedness"}, "width": "45px", "maxWidth": "45px"},
                    {"if": {"column_id": "final_rank"}, "width": "50px", "maxWidth": "50px", "fontSize": "10px"},
                ],
                style_header={
                    **TABLE_STYLE_HEADER,
                    "fontSize": "10px",
                    "padding": "4px 6px",
                    "height": "25px",
                    "fontWeight": "bold",
                    "color": "#ffffff"  # White text for headers
                },
                style_data_conditional=[
                    # Active/selected states (non-destructive)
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
                    # Remove the golden row highlights - keep cells clean
                    # Reset for structure column BEFORE applying colors
                    {
                        "if": {"column_id": "structure"},
                        "backgroundColor": "transparent",
                        "color": "#ffffff"  # Default white for structure column
                    },
                    # Theme BULLISH/BEARISH colors (must be last)
                    {
                        "if": {"filter_query": '{structure} = "BULLISH"', "column_id": "structure"},
                        "backgroundColor": "#32a852",
                        "color": "#ffffff",
                        "fontWeight": "bold",
                        "textAlign": "center",
                    },
                    {
                        "if": {"filter_query": '{structure} = "BEARISH"', "column_id": "structure"},
                        "backgroundColor": "#de3557",
                        "color": "#ffffff",
                        "fontWeight": "bold",
                        "textAlign": "center",
                    },
                ]
            )
        ],
            className="panel",
            style={"flex": "1", "paddingRight": "15px"}),

        # Right panel: preview
        html.Div([
            html.H3("Preview", style={
                "textAlign": "center",
                "color": ThemeColors.TEXT_PRIMARY,
                "marginBottom": "10px",
                "fontSize": "16px"
            }),
            dcc.Graph(
                id="ms-preview-graph",
                figure=placeholder_fig("Select a ticker on the left"),
                config={"displayModeBar": False}
            )
        ],
            className="panel",
            style={"flex": "1", "paddingLeft": "15px"})
    ],
        style={
            "display": "flex",
            "flexDirection": "row",
            "alignItems": "flex-start",
            "marginTop": "15px"
        }),

], style={"padding": "15px"})


@dash.callback(
    Output("ms-month-dropdown", "options"),
    Input("ms-search", "value")
)
def populate_month_dropdown(search_value: str) -> list:
    """
    Populate month dropdown with available months and counts.

    Args:
        search_value: Current search filter value

    Returns:
        List of dropdown options with readable month names and counts
    """
    df = load_market_structure()
    return get_month_options(df, search_value or "")


@dash.callback(
    Output("ms-table", "data"),
    [Input("ms-search", "value"),
     Input("ms-month-dropdown", "value")]
)
def update_ms_data(search_value: str, selected_month: str) -> list:
    """
    Update table data based on filters.

    Args:
        search_value: Ticker search string
        selected_month: Selected month in YYYY-MM format

    Returns:
        List of dicts representing filtered table rows
    """
    df = load_market_structure()
    df = filter_data(df, search_value or "", selected_month or "")
    return df.to_dict("records")


@dash.callback(
    Output("ms-preview-graph", "figure"),
    [Input("ms-table", "active_cell"),
     Input("ms-table", "data")],
    [State("ms-table", "page_current"),
     State("ms-table", "page_size")],
    prevent_initial_call=True
)
def update_preview(active_cell: dict, rows: list, page_current: int, page_size: int):
    """
    Update preview graph when a row is clicked.

    Args:
        active_cell: Dict with 'row' key indicating clicked cell
        rows: Current table data
        page_current: Current page number (0-indexed)
        page_size: Number of rows per page

    Returns:
        Plotly figure with highlighted expiration date
    """
    if not active_cell or not rows:
        return placeholder_fig("Select a ticker on the left")

    # Calculate absolute row index
    page_current = page_current or 0
    page_size = page_size or 25
    abs_idx = page_current * page_size + active_cell.get("row", 0)

    # Validate index
    if abs_idx < 0 or abs_idx >= len(rows):
        return placeholder_fig("Select a ticker on the left")

    # Extract row data
    row_data = rows[abs_idx]
    symbol = row_data.get("symbol")
    expiration_date = row_data.get("expiration_date")
    highlight_structure = (row_data.get("structure") or "").strip().upper()

    if not symbol:
        return placeholder_fig("Select a ticker on the left")

    try:
        # Build figure with structure-aware highlighting
        fig = make_option_chain_figure(
            symbol=symbol,
            show_unusual=True,
            highlight_expiry=expiration_date,
            highlight_structure=highlight_structure
        )

        # Force fresh autoscale (prevents sticky zoom)
        fig.update_layout(uirevision=None, autosize=True)
        fig.update_xaxes(autorange=True)
        fig.update_yaxes(autorange=True)
        fig.update_layout(yaxis2=dict(autorange=True))

        return fig
    except Exception as e:
        logger.error(f"Failed to generate preview for {symbol}: {e}")
        return placeholder_fig(f"Error loading {symbol}")