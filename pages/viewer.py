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
from dash import html, dcc, Input, Output, State, no_update
import dash_bootstrap_components as dbc  # <-- ADD THIS IMPORT

from option_project_x.scripts.utils import make_option_chain_figure
from option_project_x.scripts.live_query import make_live_option_chain_figure
from option_project_x.scripts.db_utils import get_latest_db
from option_project_x.themes.app_theme import placeholder_fig, ThemeColors
from option_project_x.scripts.option_history_scraper import get_option_history_ytd_payload

# Configure logging
logger = logging.getLogger(__name__)

# Register as Dash page
dash.register_page(__name__, path='/', name='Home')


def ticker_in_db(ticker: str) -> bool:
    """Check if ticker exists in the latest DB snapshot."""
    if not ticker:
        return False
    try:
        db_path = get_latest_db()
        with sqlite3.connect(str(db_path)) as conn:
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

        dbc.Modal(
            [
                dbc.ModalHeader(dbc.ModalTitle("Clicked Contract")),
                dbc.ModalBody(
                    id="contract-symbol-modal-body",
                    children="Click a max OI marker to inspect its contract symbol."
                ),
                dbc.ModalFooter(
                    dbc.Button(
                        "Close",
                        id="close-contract-symbol-modal",
                        n_clicks=0,
                        color="secondary"
                    )
                ),
            ],
            id="contract-symbol-modal",
            is_open=False,
            centered=True,
            size="xl",
            scrollable=True,
            dialog_style={"maxWidth": "1200px", "width": "95%"},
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

@dash.callback(
    Output("contract-symbol-modal", "is_open"),
    Output("contract-symbol-modal-body", "children"),
    Input("oi-graph", "clickData"),
    Input("close-contract-symbol-modal", "n_clicks"),
    State("contract-symbol-modal", "is_open"),
    prevent_initial_call=True,
)
def show_clicked_contract_symbol(clickData, close_clicks, is_open):
    ctx = dash.callback_context
    if not ctx.triggered:
        return no_update, no_update

    triggered_id = ctx.triggered[0]["prop_id"].split(".")[0]

    if triggered_id == "close-contract-symbol-modal":
        return False, no_update

    if triggered_id == "oi-graph":
        if not clickData or "points" not in clickData or not clickData["points"]:
            return no_update, no_update

        point = clickData["points"][0]
        customdata = point.get("customdata")

        if customdata is None:
            return True, "No contract symbol found on this marker."

        contract_symbol = None

        # Primary traces: [volume, OI, contractSymbol]
        if isinstance(customdata, (list, tuple)) and len(customdata) >= 3:
            contract_symbol = customdata[2]

        # 2nd traces: [OI, contractSymbol]
        elif isinstance(customdata, (list, tuple)) and len(customdata) >= 2:
            contract_symbol = customdata[1]

        if not contract_symbol:
            return True, "No contract symbol found on this marker."

        result = get_option_history_ytd_payload(contract_symbol)

        if result.get("error"):
            return True, html.Div([
                html.Div("Contract Symbol:", style={"fontWeight": "bold", "marginBottom": "8px"}),
                html.Code(str(contract_symbol), style={"fontSize": "15px"}),
                html.Hr(),
                html.Div(f"Error: {result['error']}", style={"color": "red"})
            ])

        top_dates = result.get("top_volume_dates_ytd", [])
        mini_fig = result.get("figure")

        return True, html.Div([
            html.Div("Contract Symbol:", style={"fontWeight": "bold", "marginBottom": "8px"}),
            html.Code(str(result["contract_symbol"]), style={"fontSize": "15px"}),

            html.Br(),
            html.Br(),

            html.Div("Yahoo History URL:", style={"fontWeight": "bold", "marginBottom": "8px"}),
            html.A(
                result["history_url"],
                href=result["history_url"],
                target="_blank",
                style={"fontSize": "14px", "wordBreak": "break-all"}
            ),

            html.Br(),
            html.Br(),

            html.Div("Top 3 Highest-Volume Dates (YTD):", style={"fontWeight": "bold", "marginBottom": "8px"}),

            html.Ul([
                html.Li(f"{item['date']} — Volume: {item['volume']:,}")
                for item in top_dates
            ]) if top_dates else html.Div("No historical volume data found."),

            html.Br(),

            dcc.Graph(
                figure=mini_fig,
                config={"displayModeBar": False},
                style={"height": "420px"}
            ) if mini_fig is not None else html.Div("No chart available.")
        ])

    return no_update, no_update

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