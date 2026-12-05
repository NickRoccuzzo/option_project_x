# File: option_project_x/pages/viewer.py
"""
Home page viewer for option chain visualization.
Supports both cached database and live yfinance queries.
NOW WITH PREMIUM VIEW TOGGLE!

MULTI-TICKER: the search bar accepts several tickers separated by commas
and/or spaces ("NVDA, MU, AAPL" or "NVDA MU AAPL"). Each one renders as its
own chart, stacked top to bottom in the order typed. Every chart is a
pattern-matching dcc.Graph, {"type": "oi-graph", "index": <TICKER>}, so the
click-to-inspect contract modal works on any of them.
"""

import logging
import re

import dash
import pandas as pd
import sqlite3
from dash import html, dcc, Input, Output, State, ALL, no_update
import dash_bootstrap_components as dbc

from option_project_x.scripts.utils import make_option_chain_figure
from option_project_x.scripts.live_query import make_live_option_chain_figure
from option_project_x.scripts.db_utils import get_latest_db
from option_project_x.themes.app_theme import (
    placeholder_fig, fit_to_container, ThemeColors, Fonts, px,
    VIEWER_CHART_HEIGHT_SINGLE, VIEWER_CHART_HEIGHT_MULTI, VIEWER_TITLE_X,
    VIEWER_CHART_WIDTH,
)
from option_project_x.scripts.option_history_scraper import get_option_history_ytd_payload

logger = logging.getLogger(__name__)
dash.register_page(__name__, path='/', name='Home')

# Most tickers one query will render. Every ticker not in the DB is a live
# yfinance pull, and they run one after another, so a long list is slow. Raise
# this if you want more; anything past it is skipped and named in the status bar.
MAX_TICKERS = 10

# Height of each chart (set in themes/app_theme.py). Width is
# VIEWER_CHART_WIDTH of the page, centered.
CHART_HEIGHT_SINGLE = px(VIEWER_CHART_HEIGHT_SINGLE)
CHART_HEIGHT_MULTI = px(VIEWER_CHART_HEIGHT_MULTI)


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
            "Enter one or more tickers in the search bar below, "
            "separated by commas or spaces",
            style={
                "fontSize": px(Fonts.HINT),
                "fontStyle": "italic",
                "textAlign": "center",
                "marginBottom": "8px",
                "color": ThemeColors.TEXT_PRIMARY
            }
        ),

        # Input controls
        html.Div([
            dcc.Input(
                id='ticker-input',
                type='text',
                value='',
                placeholder="(AAPL, MSFT NVDA, etc...)",
                debounce=True,
                style={
                    'width': '260px',
                    'marginRight': '15px',
                    'padding': '6px 10px',
                    'borderRadius': '4px',
                    'border': f'1px solid {ThemeColors.INPUT_BORDER}',
                    'backgroundColor': ThemeColors.INPUT_BG,
                    'color': ThemeColors.INPUT_TEXT
                }
            ),
            dcc.Checklist(
                id='use-live-data',
                options=[{'label': ' Live Query', 'value': 'live'}],
                value=[],
                inline=True,
                style={
                    "fontSize": px(Fonts.CHECKBOX),
                    "fontWeight": "bold",
                    "marginRight": "15px",
                    "color": ThemeColors.LIVE_ACCENT
                }
            ),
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
            'justifyContent': 'center',
            'marginBottom': '16px'
        }),

        # Status indicator
        html.Div(
            id='data-source-indicator',
            style={
                'fontSize': px(Fonts.CONTROL),
                'fontStyle': 'italic',
                'textAlign': 'center',
                'marginBottom': '12px',
                'color': ThemeColors.STATUS_TEXT,
                'padding': '6px 10px',
                'backgroundColor': ThemeColors.STATUS_BG,
                'borderRadius': '4px',
                'border': f'1px solid {ThemeColors.STATUS_BORDER}'
            }
        ),

        # Chart container. The callback fills this with one panel per ticker.
        # The starting placeholder deliberately has no id, so it never feeds
        # the contract-modal callback.
        html.Div(
            id='charts-container',
            children=_placeholder_panel("Type a ticker and press Enter"),
        ),

        # Contract symbol modal (existing)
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


# ── Callbacks ─────────────────────────────────────────────────────────────────

@dash.callback(
    [Output('charts-container', 'children'),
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
    ctx = dash.callback_context
    view_mode = 'oi'

    if ctx.triggered:
        button_id = ctx.triggered[0]['prop_id'].split('.')[0]
        if button_id == 'btn-premium-view':
            view_mode = 'premium'
        elif button_id == 'btn-oi-view':
            view_mode = 'oi'

    oi_color = 'primary' if view_mode == 'oi' else 'secondary'
    premium_color = 'primary' if view_mode == 'premium' else 'secondary'

    if not n_submit or not symbol:
        return (
            _placeholder_panel("Type a ticker and press Enter"),
            "",
            oi_color,
            premium_color
        )

    tickers, rejected = _parse_tickers(symbol)
    skipped = tickers[MAX_TICKERS:]
    tickers = tickers[:MAX_TICKERS]

    if not tickers:
        msg = "Invalid ticker symbol"
        if rejected:
            msg += f": {', '.join(rejected)}"
        return _placeholder_panel(msg), msg, oi_color, premium_color

    use_live = 'live' in (live_list or [])
    logger.info(f"Viewer query: symbols={tickers}, use_live={use_live}, view_mode={view_mode}")

    height = CHART_HEIGHT_SINGLE if len(tickers) == 1 else CHART_HEIGHT_MULTI
    panels, lines = [], []
    for sym in tickers:
        # One ticker failing must not take the rest down with it.
        try:
            fig, indicator = _query_one(sym, view_mode, use_live)
        except Exception as e:
            logger.error(f"Viewer query failed for {sym}: {e}")
            indicator = f"{sym}: error - {e}"
            fig = placeholder_fig(indicator)
        panels.append(_chart_panel(sym, fig, height, show_title=len(tickers) > 1))
        lines.append(html.Div(indicator))

    # Anything the parser threw out, or that went past the cap, is named
    # rather than silently dropped.
    if rejected:
        lines.append(html.Div(f"Ignored (not 1-5 letters): {', '.join(rejected)}",
                              style={'color': ThemeColors.WARNING_TEXT}))
    if skipped:
        lines.append(html.Div(f"Skipped (over the {MAX_TICKERS}-ticker limit): "
                              f"{', '.join(skipped)}",
                              style={'color': ThemeColors.WARNING_TEXT}))

    return panels, lines, oi_color, premium_color


@dash.callback(
    Output("contract-symbol-modal", "is_open"),
    Output("contract-symbol-modal-body", "children"),
    # ALL = every chart currently on the page, however many tickers were typed.
    Input({"type": "oi-graph", "index": ALL}, "clickData"),
    Input("close-contract-symbol-modal", "n_clicks"),
    State("contract-symbol-modal", "is_open"),
    prevent_initial_call=True,
)
def show_clicked_contract_symbol(all_click_data, close_clicks, is_open):
    ctx = dash.callback_context
    if not ctx.triggered:
        return no_update, no_update

    triggered_id = ctx.triggered_id

    if triggered_id == "close-contract-symbol-modal":
        return False, no_update

    # A pattern-matching id arrives as a dict. Take the clickData of the one
    # chart that fired. A fresh query renders new charts, which also fires
    # this callback with empty clickData; the guard below ignores that, so
    # the modal does not pop open just because new charts loaded.
    if isinstance(triggered_id, dict) and triggered_id.get("type") == "oi-graph":
        clickData = ctx.triggered[0].get("value")
        if not clickData or "points" not in clickData or not clickData["points"]:
            return no_update, no_update

        point = clickData["points"][0]
        customdata = point.get("customdata")

        # OI bars and the top-volume circles carry no customdata. Only the
        # chain's contract squares do, so anything else is ignored.
        if customdata is None:
            return no_update, no_update

        contract_symbol = None

        if isinstance(customdata, (list, tuple)) and len(customdata) >= 3:
            contract_symbol = customdata[2]
        elif isinstance(customdata, (list, tuple)) and len(customdata) >= 2:
            contract_symbol = customdata[1]

        if not contract_symbol:
            return True, "No contract symbol found on this marker."

        result = get_option_history_ytd_payload(contract_symbol)

        if result.get("error"):
            return True, html.Div([
                html.Div("Contract Symbol:", style={"fontWeight": "bold", "marginBottom": "8px"}),
                html.Code(str(contract_symbol), style={"fontSize": px(Fonts.MODAL_CODE)}),
                html.Hr(),
                html.Div(f"Error: {result['error']}", style={"color": ThemeColors.ERROR_TEXT})
            ])

        top_dates = result.get("top_volume_dates_ytd", [])
        mini_fig = result.get("figure")

        return True, html.Div([
            html.Div("Contract Symbol:", style={"fontWeight": "bold", "marginBottom": "8px"}),
            html.Code(str(result["contract_symbol"]), style={"fontSize": px(Fonts.MODAL_CODE)}),
            html.Br(), html.Br(),
            html.Div("Yahoo History URL:", style={"fontWeight": "bold", "marginBottom": "8px"}),
            html.A(
                result["history_url"],
                href=result["history_url"],
                target="_blank",
                style={"fontSize": px(Fonts.MODAL_LINK), "wordBreak": "break-all"}
            ),
            html.Br(), html.Br(),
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


# ── Helper functions ──────────────────────────────────────────────────────────

_TICKER_RE = re.compile(r"^[A-Z]{1,5}$")


def _parse_tickers(raw) -> tuple[list[str], list[str]]:
    """
    Split the search box into tickers.

    Commas, spaces, or any mix of the two are delimiters, so "NVDA, MU, AAPL",
    "NVDA MU AAPL" and "nvda,mu  aapl" all give ['NVDA', 'MU', 'AAPL'].
    A valid ticker is 1-5 letters. Anything else is returned separately as
    rejected so the status bar can name it. Duplicates are dropped, keeping
    the first occurrence, so charts stay in the order they were typed.

    Replaces _sanitize_symbol, which kept only the first comma-separated
    ticker.
    """
    if isinstance(raw, list):
        raw = " ".join(str(x) for x in raw)
    tokens = [t for t in re.split(r"[,\s]+", str(raw or "").upper()) if t]

    tickers, rejected, seen = [], [], set()
    for t in tokens:
        if not _TICKER_RE.match(t):
            rejected.append(t)
        elif t not in seen:
            seen.add(t)
            tickers.append(t)
    return tickers, rejected


def _query_one(symbol: str, view_mode: str, use_live: bool) -> tuple:
    """Same live / cached / fallback routing as before, for one ticker."""
    if use_live:
        return _handle_live_query(symbol, view_mode)
    if ticker_in_db(symbol):
        return _handle_db_query(symbol, view_mode)
    return _handle_fallback_query(symbol, view_mode)


def _chart_panel(symbol: str, fig, height: str, show_title: bool):
    """One ticker's chart in its own centered panel."""
    children = []
    if show_title:
        children.append(html.Div(symbol, style={
            'fontSize': px(Fonts.PANEL_TITLE), 'fontWeight': 'bold', 'textAlign': 'center',
            'color': ThemeColors.TEXT_PRIMARY, 'marginBottom': '4px'}))
    children.append(dcc.Graph(
        id={'type': 'oi-graph', 'index': symbol},
        figure=fit_to_container(fig, title_x=VIEWER_TITLE_X),
        config={'displayModeBar': False},
        style={'width': '100%', 'height': height},
    ))
    return html.Div(children, className="panel",
                    style={'width': VIEWER_CHART_WIDTH, 'margin': '0 auto 16px auto'})


def _placeholder_panel(message: str):
    """Placeholder chart. No id, so it can never trigger the contract modal."""
    return html.Div(
        dcc.Graph(
            figure=fit_to_container(placeholder_fig(message)),
            config={'displayModeBar': False},
            style={'width': '100%', 'height': CHART_HEIGHT_SINGLE},
        ),
        className="panel",
        style={'width': VIEWER_CHART_WIDTH, 'margin': '0 auto'},
    )


def _count_annotation_markers(fig) -> int:
    count = 0
    for trace in fig.data:
        if hasattr(trace, 'mode') and hasattr(trace, 'showlegend'):
            if trace.mode == 'markers' and not trace.showlegend:
                count += 1
    return count


def _handle_live_query(symbol: str, view_mode: str) -> tuple:
    fig, error, _ = make_live_option_chain_figure(symbol, view_mode=view_mode)
    if error:
        indicator = f"Error fetching live data: {error}"
        return placeholder_fig(indicator), indicator
    num_annotations = _count_annotation_markers(fig)
    annotation_status = f" ({num_annotations} top contracts)" if num_annotations > 0 else ""
    view_label = "PREMIUM" if view_mode == 'premium' else "OI"
    indicator = f"Showing LIVE {view_label} data for {symbol}{annotation_status}"
    return fig, indicator


def _handle_db_query(symbol: str, view_mode: str) -> tuple:
    try:
        fig = make_option_chain_figure(symbol, view_mode=view_mode)
        num_annotations = _count_annotation_markers(fig)
        annotation_status = f" ({num_annotations} top contracts)" if num_annotations > 0 else ""
        view_label = "PREMIUM" if view_mode == 'premium' else "OI"
        indicator = f"Showing cached {view_label} data for {symbol}{annotation_status}"
        return fig, indicator
    except Exception as e:
        logger.error(f"Database query failed for {symbol}: {e}")
        return _handle_fallback_query(symbol, view_mode)


def _handle_fallback_query(symbol: str, view_mode: str) -> tuple:
    fig, error, _ = make_live_option_chain_figure(symbol, view_mode=view_mode)
    if error:
        indicator = f"{symbol} not in database. Error fetching live: {error}"
        return placeholder_fig(indicator), indicator
    num_annotations = _count_annotation_markers(fig)
    annotation_status = f" ({num_annotations} top contracts)" if num_annotations > 0 else ""
    view_label = "PREMIUM" if view_mode == 'premium' else "OI"
    indicator = f"{symbol} not in database - Showing LIVE {view_label} data{annotation_status}"
    return fig, indicator