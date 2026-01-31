# File: option_project_x/pages/viewer.py
# UPDATED VERSION - Add toggle button and update callback

"""
Home page viewer for option chain visualization.
Supports both cached database and live yfinance queries.
NOW WITH PREMIUM VIEW TOGGLE!
"""

import logging
from pathlib import Path

import dash
import pandas as pd
import sqlite3
from dash import html, dcc, Input, Output, State
import dash_bootstrap_components as dbc  # <-- ADD THIS IMPORT

from option_project_x.scripts.utils import make_option_chain_figure
from option_project_x.scripts.live_query import make_live_option_chain_figure
from option_project_x.themes.app_theme import placeholder_fig, ThemeColors

# Configure logging
logger = logging.getLogger(__name__)

# Register as Dash page
dash.register_page(__name__, path='/', name='Home')

# Use Path for cross-platform compatibility
SQLITE_DB_PATH = Path('options.db')


def ticker_in_db(ticker: str) -> bool:
    """
    Check if ticker exists in the database.

    Args:
        ticker: Stock symbol to check

    Returns:
        True if ticker exists in database, False otherwise
    """
    if not ticker or not SQLITE_DB_PATH.exists():
        return False

    try:
        with sqlite3.connect(str(SQLITE_DB_PATH)) as conn:
            df = pd.read_sql_query(
                "SELECT 1 FROM option_chain WHERE ticker = ? LIMIT 1",
                conn,
                params=[ticker.upper()]
            )
            return not df.empty
    except Exception as e:
        logger.warning(f"Database check failed for {ticker}: {e}")
        return False


def layout():
    """Generate the page layout."""
    return html.Div([
        # Instructions
        html.P(
            "Enter ticker in the search bar below",
            style={
                "fontSize": "10px",
                "fontStyle": "italic",
                "marginBottom": "8px",
                "color": ThemeColors.TEXT_PRIMARY
            }
        ),

        # Input controls - UPDATED WITH TOGGLE BUTTONS
        html.Div([
            dcc.Input(
                id='ticker-input',
                type='text',
                value='',
                placeholder="(AAPL, MSFT, etc...)",
                debounce=True,  # Only trigger on Enter or blur
                style={
                    'width': '200px',
                    'marginRight': '15px',
                    'padding': '6px 10px',
                    'borderRadius': '4px',
                    'border': '1px solid #495057',
                    'backgroundColor': '#495057',
                    'color': 'white'
                }
            ),
            dcc.Checklist(
                id='use-live-data',
                options=[{'label': ' Live Query', 'value': 'live'}],
                value=[],
                inline=True,
                style={
                    "fontSize": "13px",
                    "fontWeight": "bold",
                    "marginRight": "15px",
                    "color": "#ff6b6b"
                }
            ),
            # NEW: Toggle buttons for view mode
            dbc.ButtonGroup([
                dbc.Button(
                    "Open Interest",
                    id="btn-oi-view",
                    color="primary",
                    size="sm",
                    className="me-1"
                ),
                dbc.Button(
                    "Premium",
                    id="btn-premium-view",
                    color="secondary",
                    size="sm"
                ),
            ], size="sm"),
        ], style={
            'display': 'flex',
            'alignItems': 'center',
            'marginBottom': '16px'
        }),

        # Status indicator
        html.Div(
            id='data-source-indicator',
            style={
                'fontSize': '11px',
                'fontStyle': 'italic',
                'marginBottom': '12px',
                'color': '#6c757d',
                'padding': '6px 10px',
                'backgroundColor': 'rgba(108, 117, 125, 0.1)',
                'borderRadius': '4px',
                'border': '1px solid rgba(108, 117, 125, 0.2)'
            }
        ),

        # Chart container
        html.Div(
            dcc.Graph(
                id='oi-graph',
                figure=placeholder_fig("Type a ticker and press Enter"),
                config={'displayModeBar': False},
                style={'width': '100%', 'height': '700px'}
            ),
            className="panel",
            style={'width': '100%'}
        ),

    ], style={'padding': '20px'})


# UPDATED CALLBACK - Now handles view mode switching
@dash.callback(
    [Output('oi-graph', 'figure'),
     Output('data-source-indicator', 'children'),
     Output('btn-oi-view', 'color'),
     Output('btn-premium-view', 'color')],
    [Input('ticker-input', 'n_submit'),
     Input('btn-oi-view', 'n_clicks'),
     Input('btn-premium-view', 'n_clicks')],
    [State('ticker-input', 'value'),
     State('use-live-data', 'value')],
)
def update_graph(n_submit, oi_clicks, premium_clicks, symbol, live_list):
    """
    Update the option chain graph based on user input.
    Now supports toggling between OI and Premium views.

    Args:
        n_submit: Number of times Enter was pressed
        oi_clicks: Number of times OI button clicked
        premium_clicks: Number of times Premium button clicked
        symbol: Ticker symbol entered by user
        live_list: List containing 'live' if live query is enabled

    Returns:
        Tuple of (figure, status_message, oi_button_color, premium_button_color)
    """
    # Determine which button was clicked
    ctx = dash.callback_context
    view_mode = 'oi'  # Default

    if ctx.triggered:
        button_id = ctx.triggered[0]['prop_id'].split('.')[0]
        if button_id == 'btn-premium-view':
            view_mode = 'premium'
        elif button_id == 'btn-oi-view':
            view_mode = 'oi'

    # Set button colors based on active view
    oi_color = 'primary' if view_mode == 'oi' else 'secondary'
    premium_color = 'primary' if view_mode == 'premium' else 'secondary'

    # Initial state - no input yet
    if not n_submit or not symbol:
        return (
            placeholder_fig("Type a ticker and press Enter"),
            "",
            oi_color,
            premium_color
        )

    # Sanitize input
    symbol = _sanitize_symbol(symbol)
    if not symbol:
        msg = "Invalid ticker symbol"
        return placeholder_fig(msg), msg, oi_color, premium_color

    use_live = 'live' in (live_list or [])
    logger.info(f"Viewer query: symbol={symbol}, use_live={use_live}, view_mode={view_mode}")

    # Live query mode
    if use_live:
        fig, indicator = _handle_live_query(symbol, view_mode)
        return fig, indicator, oi_color, premium_color

    # Check database first
    in_db = ticker_in_db(symbol)

    if in_db:
        fig, indicator = _handle_db_query(symbol, view_mode)
        return fig, indicator, oi_color, premium_color

    # Not in DB - fall back to live
    fig, indicator = _handle_fallback_query(symbol, view_mode)
    return fig, indicator, oi_color, premium_color


def _sanitize_symbol(symbol) -> str:
    """
    Clean and validate ticker symbol input.

    Args:
        symbol: Raw user input

    Returns:
        Cleaned uppercase symbol or empty string if invalid
    """
    # Handle list input (shouldn't happen, but be defensive)
    if isinstance(symbol, list):
        symbol = symbol[0] if symbol else ""

    # Handle comma-separated input (take first)
    if isinstance(symbol, str) and "," in symbol:
        symbol = symbol.split(",")[0]

    # Clean and validate
    symbol = str(symbol).strip().upper()

    # Basic validation - alphanumeric and common ticker chars only
    if not symbol or not all(c.isalnum() or c in '-.' for c in symbol):
        return ""

    return symbol


def _count_annotation_markers(fig) -> int:
    """
    Count the number of annotation markers in the figure.
    These are marker-only traces with showlegend=False.
    """
    count = 0
    for trace in fig.data:
        # Check if it's a Scatter trace with markers and no legend
        if hasattr(trace, 'mode') and hasattr(trace, 'showlegend'):
            if trace.mode == 'markers' and not trace.showlegend:
                count += 1
    return count


def _handle_live_query(symbol: str, view_mode: str) -> tuple:
    """Handle live data query from yfinance."""
    fig, error, _ = make_live_option_chain_figure(symbol, view_mode=view_mode)

    if error:
        indicator = f"Error fetching live data: {error}"
        return placeholder_fig(indicator), indicator

    # Count annotations (top 3 volume contracts)
    num_annotations = _count_annotation_markers(fig)
    annotation_status = f" ({num_annotations} top contracts)" if num_annotations > 0 else ""
    view_label = "PREMIUM" if view_mode == 'premium' else "OI"
    indicator = f"Showing LIVE {view_label} data for {symbol}{annotation_status}"

    return fig, indicator


def _handle_db_query(symbol: str, view_mode: str) -> tuple:
    """Handle cached database query."""
    try:
        fig = make_option_chain_figure(symbol, view_mode=view_mode)

        # Count annotations (top 3 volume contracts)
        num_annotations = _count_annotation_markers(fig)
        annotation_status = f" ({num_annotations} top contracts)" if num_annotations > 0 else ""
        view_label = "PREMIUM" if view_mode == 'premium' else "OI"
        indicator = f"Showing cached {view_label} data for {symbol}{annotation_status}"

        return fig, indicator
    except Exception as e:
        logger.error(f"Database query failed for {symbol}: {e}")
        # Fall back to live on DB error
        return _handle_fallback_query(symbol, view_mode)


def _handle_fallback_query(symbol: str, view_mode: str) -> tuple:
    """Handle fallback to live query when not in database."""
    fig, error, _ = make_live_option_chain_figure(symbol, view_mode=view_mode)

    if error:
        indicator = f"{symbol} not in database. Error fetching live: {error}"
        return placeholder_fig(indicator), indicator

    # Count annotations (top 3 volume contracts)
    num_annotations = _count_annotation_markers(fig)
    annotation_status = f" ({num_annotations} top contracts)" if num_annotations > 0 else ""
    view_label = "PREMIUM" if view_mode == 'premium' else "OI"
    indicator = f"{symbol} not in database - Showing LIVE {view_label} data{annotation_status}"

    return fig, indicator