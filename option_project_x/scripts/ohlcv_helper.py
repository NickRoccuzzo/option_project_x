# File: option_project_x/scripts/ohlcv_helper.py
"""
Fast OHLCV database helpers for the price chart button integration.

Imported by:
  - make_option_chain_figure()    in utils.py
  - make_live_option_chain_figure() in live_query.py

The button embeds a relayout event ({ohlcv_chart_requested: True}) into
the Plotly figure; the Dash callback in ohlcv_dash_wiring.py catches it,
calls build_ohlcv_figure(), and shows it in a modal overlay.
"""

import os
import sqlite3
import logging
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from option_project_x.themes.app_theme import ThemeColors, Fonts, px

logger = logging.getLogger(__name__)

# ── Config ────────────────────────────────────────────────────────────────────
# Priority: OHLCV_DB_PATH env var → two directories up from this file.
# Set the env var in your shell / .env / launch config if the DB lives elsewhere.
_DEFAULT_DB = Path(__file__).parent.parent / "OHLCV.db"
OHLCV_DB_PATH: Path = Path(os.getenv("OHLCV_DB_PATH", str(_DEFAULT_DB)))


# ── Database helpers ──────────────────────────────────────────────────────────

def symbol_in_ohlcv(symbol: str) -> bool:
    """
    Return True if *symbol* has at least one row in ohlcv table.
    Used to gate the price-chart button — no point showing it for tickers
    we have no history for.
    """
    try:
        with sqlite3.connect(OHLCV_DB_PATH) as conn:
            cur = conn.execute(
                "SELECT 1 FROM ohlcv WHERE symbol = ? LIMIT 1",
                (symbol.upper(),),
            )
            return cur.fetchone() is not None
    except Exception as exc:
        logger.warning("ohlcv_helper.symbol_in_ohlcv error for %s: %s", symbol, exc)
        return False


def load_ohlcv(symbol: str) -> pd.DataFrame:
    """
    Fast single-symbol query: SELECT date, open, high, low, close, volume.
    Returns an empty DataFrame on error or if the symbol is not found.
    """
    try:
        with sqlite3.connect(OHLCV_DB_PATH) as conn:
            df = pd.read_sql_query(
                "SELECT date, open, high, low, close, volume "
                "FROM ohlcv WHERE symbol = ? ORDER BY date",
                conn,
                params=(symbol.upper(),),
            )
        df["date"] = pd.to_datetime(df["date"])
        return df
    except Exception as exc:
        logger.warning("ohlcv_helper.load_ohlcv error for %s: %s", symbol, exc)
        return pd.DataFrame()


# ── Figure builder ────────────────────────────────────────────────────────────

def build_ohlcv_figure(symbol: str, df: pd.DataFrame | None = None) -> go.Figure:
    """
    Candlestick (top 75%) + color-coded volume bars (bottom 25%).
    Dark theme to match the rest of your option chain app.

    Args:
        symbol:  Ticker string, e.g. "AAPL".
        df:      Pre-loaded DataFrame (skip the DB query if you already have it).
                 If None, queries OHLCV.db automatically.

    Returns:
        go.Figure — an empty figure with an error annotation if no data found.
    """
    if df is None:
        df = load_ohlcv(symbol)

    if df.empty:
        fig = go.Figure()
        fig.add_annotation(
            text=f"No OHLCV data found for <b>{symbol}</b>",
            xref="paper", yref="paper",
            x=0.5, y=0.5,
            showarrow=False,
            font=dict(size=Fonts.OHLCV_EMPTY, color=ThemeColors.OHLCV_MUTED_TEXT),
        )
        fig.update_layout(
            template="plotly_dark",
            paper_bgcolor=ThemeColors.OHLCV_BG,
            plot_bgcolor=ThemeColors.OHLCV_BG,
        )
        return fig

    # ── Two-row subplot ───────────────────────────────────────────────────────
    fig = make_subplots(
        rows=2, cols=1,
        shared_xaxes=True,
        vertical_spacing=0.03,
        row_heights=[0.75, 0.25],
    )

    # Candlestick
    fig.add_trace(
        go.Candlestick(
            x=df["date"],
            open=df["open"],
            high=df["high"],
            low=df["low"],
            close=df["close"],
            name=symbol,
            increasing_line_color=ThemeColors.OHLCV_UP,
            decreasing_line_color=ThemeColors.OHLCV_DOWN,
            increasing_fillcolor=ThemeColors.OHLCV_UP,
            decreasing_fillcolor=ThemeColors.OHLCV_DOWN,
        ),
        row=1, col=1,
    )

    # Volume bars, colour-coded by daily direction
    colors = [
        ThemeColors.OHLCV_UP if float(c) >= float(o) else ThemeColors.OHLCV_DOWN
        for c, o in zip(df["close"], df["open"])
    ]
    fig.add_trace(
        go.Bar(
            x=df["date"],
            y=df["volume"],
            name="Volume",
            marker_color=colors,
            opacity=0.65,
        ),
        row=2, col=1,
    )

    # ── Layout ────────────────────────────────────────────────────────────────
    date_min = df["date"].min().strftime("%b %d %Y")
    date_max = df["date"].max().strftime("%b %d %Y")

    # Default view: last 7 calendar days (1W)
    range_end = df["date"].max()
    range_start = range_end - pd.Timedelta(days=7)

    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor=ThemeColors.OHLCV_BG,
        plot_bgcolor=ThemeColors.OHLCV_PLOT_BG,
        title=dict(
            text=(
                f"<b>{symbol}</b>  ·  Price History  ·  "
                f"{date_min} → {date_max}  ·  {len(df):,} sessions"
            ),
            font=dict(size=Fonts.OHLCV_TITLE, color=ThemeColors.OHLCV_TEXT),
            x=0.01,
        ),
        hovermode="x unified",
        legend=dict(
            orientation="h", y=1.04, x=1,
            xanchor="right", font_size=Fonts.OHLCV_SMALL,
        ),
        margin=dict(l=50, r=20, t=55, b=30),
        height=520,
    )

    # Range selector on top (candlestick) axis only.
    # type="date" is required for step-based buttons to work on subplot axes.
    # range= sets the 1W default on initial render.
    fig.update_xaxes(
        type="date",
        rangeslider_visible=False,
        range=[range_start.isoformat(), range_end.isoformat()],
        rangeselector=dict(
            activecolor=ThemeColors.OHLCV_UP,
            bgcolor=ThemeColors.OHLCV_BG,
            font=dict(color=ThemeColors.OHLCV_TEXT, size=Fonts.OHLCV_SMALL),
            buttons=[
                dict(count=7,  label="1W",  step="day",   stepmode="backward"),
                dict(count=1,  label="1M",  step="month", stepmode="backward"),
                dict(count=6,  label="6M",  step="month", stepmode="backward"),
                dict(count=1,  label="YTD", step="year",  stepmode="todate"),
                dict(count=1,  label="1Y",  step="year",  stepmode="backward"),
                dict(count=5,  label="5Y",  step="year",  stepmode="backward"),
                dict(step="all", label="All"),
            ],
        ),
        row=1, col=1,
    )
    # Bottom axis: type=date so it stays in sync when the top axis zooms.
    fig.update_xaxes(type="date", rangeslider_visible=False, row=2, col=1)
    fig.update_yaxes(title_text="Price (USD)", title_font_size=Fonts.OHLCV_SMALL, row=1, col=1)
    fig.update_yaxes(title_text="Volume",      title_font_size=Fonts.OHLCV_SMALL, row=2, col=1)

    return fig


# ── Button spec ───────────────────────────────────────────────────────────────

def price_chart_button_spec() -> dict:
    """
    Plotly updatemenus dict to append to a figure's updatemenus list.

    When the user clicks "📈 Price Chart", Plotly fires:
        Plotly.relayout(graphDiv, {"ohlcv_chart_requested": True})
    Dash exposes this as `relayoutData` on the dcc.Graph component,
    which the callback in ohlcv_dash_wiring.py catches.

    Positioning:
        x=1.0, y=1.13 places it in the top-right corner of the chart area,
        just above the existing Plotly modebar. Adjust if it overlaps your
        title or other layout elements.
    """
    return dict(
        type="buttons",
        showactive=False,
        direction="left",
        x=1.0,
        y=1.13,
        xanchor="right",
        yanchor="top",
        pad=dict(r=0, t=0),
        bgcolor=ThemeColors.OHLCV_UP,
        bordercolor=ThemeColors.OHLCV_BUTTON_BORDER,
        borderwidth=1,
        font=dict(color=ThemeColors.TEXT_ON_DARK, size=Fonts.OHLCV_BUTTON),
        buttons=[
            dict(
                label="📈 Price Chart",
                method="relayout",
                args=[{"ohlcv_chart_requested": True}],
            )
        ],
    )


# ── Dash overlay layout helper ────────────────────────────────────────────────
# Style constants shared by every page that embeds the overlay.
# Import them into each page callback so the show/hide dicts stay in sync.

OVERLAY_HIDDEN_STYLE: dict = {"display": "none"}

OVERLAY_VISIBLE_STYLE: dict = {
    "position": "fixed",
    "top": 0,
    "right": 0,
    "width": "62vw",
    "height": "100vh",
    "backgroundColor": ThemeColors.OHLCV_BG,
    "borderLeft": f"2px solid {ThemeColors.OHLCV_BORDER}",
    "boxShadow": f"-6px 0 24px {ThemeColors.OHLCV_OVERLAY_SHADOW}",
    "zIndex": 9999,
    "display": "flex",
    "flexDirection": "column",
    "padding": "0",
}


def make_ohlcv_overlay_layout(id_prefix: str):
    """
    Build the slide-over price chart panel for a Dash page.

    Each page passes its own *id_prefix* so component IDs stay unique
    across the multi-page app (avoids "duplicate component ID" errors).

    Args:
        id_prefix:  e.g. "viewer-ohlcv" or "ms-ohlcv"

    Component IDs produced:
        {id_prefix}-overlay   — outer Div; callback toggles display none↔flex
        {id_prefix}-close-btn — ✕ Close button
        {id_prefix}-graph     — dcc.Graph that renders the price chart

    Typical usage (add as last child of your page's top-level html.Div):
        layout = html.Div([
            ...,
            make_ohlcv_overlay_layout("viewer-ohlcv"),
        ])
    """
    from dash import html, dcc   # local import keeps this module importable
                                  # in non-Dash contexts (tests, scripts, etc.)

    _header = {
        "display": "flex",
        "alignItems": "center",
        "justifyContent": "space-between",
        "padding": "12px 18px",
        "borderBottom": f"1px solid {ThemeColors.OHLCV_BORDER}",
        "backgroundColor": ThemeColors.OHLCV_PLOT_BG,
        "flexShrink": 0,
    }
    _close_btn = {
        "background": "none",
        "border": f"1px solid {ThemeColors.OHLCV_BUTTON_BORDER}",
        "color": ThemeColors.OHLCV_TEXT,
        "borderRadius": "4px",
        "padding": "4px 12px",
        "cursor": "pointer",
        "fontSize": px(Fonts.OVERLAY_CLOSE),
    }

    return html.Div(
        id=f"{id_prefix}-overlay",
        style=OVERLAY_HIDDEN_STYLE,
        children=[
            html.Div(
                style=_header,
                children=[
                    html.Span(
                        "Price History",
                        style={"color": ThemeColors.OHLCV_TITLE_ACCENT, "fontWeight": "700", "fontSize": px(Fonts.OVERLAY_TITLE)},
                    ),
                    html.Button(
                        "✕ Close",
                        id=f"{id_prefix}-close-btn",
                        style=_close_btn,
                        n_clicks=0,
                    ),
                ],
            ),
            dcc.Graph(
                id=f"{id_prefix}-graph",
                config={"displayModeBar": True, "scrollZoom": True},
                style={"flex": 1, "minHeight": 0},
            ),
        ],
    )