#!/usr/bin/env python3
"""
Price Chart Visualizer - +Menu, EMAs (20/50/100/200), and Candles/Line toggle
Updated with volume analytics, yfinance integration, and UI improvements
"""

import sqlite3
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import dash
from dash import dcc, html, Input, Output, State, ctx
import dash_bootstrap_components as dbc
from datetime import datetime, timedelta
import logging
import os
import yfinance as yf
from typing import Dict, Optional, Tuple

# ----------------------------
# Placement fine-tuning knobs
# ----------------------------
GRAPH_TOP_MARGIN = 140  # increased headroom for title + volume info + buttons
INDICATORS_BUTTON_TOP_PX = 115  # moved down to accommodate volume info
INDICATORS_BUTTON_LEFT_PX = 12
CHART_TYPE_BUTTONS_TOP_PX = 115
CHART_TYPE_BUTTONS_RIGHT_PX = 12

# EMA color map
EMA_COLORS = {
    20: "#1f77b4",  # blue
    50: "#ff7f0e",  # orange
    100: "#2ca02c",  # green
    200: "#d62728",  # red
}

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class PriceChartVisualizer:
    def __init__(self, db_file: str = 'pricehistorydb.db'):
        self.db_file = os.path.abspath(db_file)

        logger.info("=== INITIALIZING PRICE CHART VISUALIZER ===")
        logger.info(f"Database file: {self.db_file}")
        logger.info(f"Database exists: {os.path.exists(self.db_file)}")

        if not os.path.exists(self.db_file):
            raise FileNotFoundError(f"Database file not found: {self.db_file}")

        self.app = dash.Dash(__name__, external_stylesheets=[dbc.themes.BOOTSTRAP])
        self.setup_layout()
        self.setup_callbacks()

    def connect_db(self):
        conn = sqlite3.connect(self.db_file)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def get_ticker_info(self, symbol: str):
        try:
            conn = self.connect_db()
            query = '''
                SELECT t.ticker_id, t.symbol, t.full_name, s.sector_name, i.industry_name
                FROM tickers t
                JOIN industries i ON t.industry_id = i.industry_id
                JOIN sectors s ON i.sector_id = s.sector_id
                WHERE UPPER(t.symbol) = UPPER(?)
            '''
            cursor = conn.cursor()
            cursor.execute(query, (symbol.upper(),))
            result = cursor.fetchone()
            conn.close()
            if result:
                return {
                    'ticker_id': result[0],
                    'symbol': result[1],
                    'full_name': result[2],
                    'sector_name': result[3],
                    'industry_name': result[4]
                }
            return None
        except Exception as e:
            logger.error(f"Error getting ticker info for {symbol}: {e}")
            return None

    def get_price_data(self, ticker_id: int, period: str):
        logger.info(f"=== GETTING PRICE DATA FOR TICKER_ID {ticker_id} ===")
        try:
            conn = self.connect_db()
            cursor = conn.cursor()

            cursor.execute('SELECT COUNT(*) FROM ohlcv WHERE ticker_id = ?', (ticker_id,))
            total_records = cursor.fetchone()[0]
            logger.info(f"COUNT: {total_records} rows for ticker_id {ticker_id}")

            if total_records == 0:
                conn.close()
                return pd.DataFrame()

            end_date = datetime.now()
            if period == '1d':
                start_date = end_date - timedelta(days=2)
            elif period == '5d':
                start_date = end_date - timedelta(days=10)
            elif period == '30d':
                start_date = end_date - timedelta(days=35)
            elif period == '90d':
                start_date = end_date - timedelta(days=95)
            elif period == '1y':
                start_date = end_date - timedelta(days=370)
            elif period == '5y':
                start_date = end_date - timedelta(days=365 * 5 + 5)
            else:  # max
                start_date = datetime(1900, 1, 1)

            start_date_str = start_date.strftime('%Y-%m-%d')
            logger.info(f"Querying from {start_date_str}")

            cursor.execute('''
                SELECT date, open_price, high_price, low_price, close_price, volume
                FROM ohlcv
                WHERE ticker_id = ? AND date >= ?
                ORDER BY date
            ''', (ticker_id, start_date_str))

            rows = cursor.fetchall()
            conn.close()

            if rows:
                df = pd.DataFrame(rows, columns=['date', 'open_price', 'high_price',
                                                 'low_price', 'close_price', 'volume'])
                df['date'] = pd.to_datetime(df['date'])
                return df.sort_values('date')
            return pd.DataFrame()

        except Exception as e:
            logger.error(f"Error: {e}")
            return pd.DataFrame()

    def calculate_average_volume(self, data: pd.DataFrame) -> Optional[float]:
        """Calculate average volume from historical data"""
        if data.empty or 'volume' not in data.columns:
            return None

        # Filter out zero volumes and calculate mean
        valid_volumes = data[data['volume'] > 0]['volume']
        if len(valid_volumes) == 0:
            return None

        return valid_volumes.mean()

    def get_current_price_and_volume(self, symbol: str) -> Tuple[Optional[float], Optional[float]]:
        """Get current price and volume from yfinance"""
        try:
            ticker = yf.Ticker(symbol)
            info = ticker.info

            # Get current price
            current_price = info.get('currentPrice')
            if not current_price:
                current_price = info.get('regularMarketPrice')
            if not current_price:
                current_price = info.get('previousClose')

            # Get current volume (today's volume or last trading day)
            current_volume = info.get('volume')
            if not current_volume:
                current_volume = info.get('regularMarketVolume')

            return current_price, current_volume

        except Exception as e:
            logger.error(f"Error fetching current data for {symbol}: {e}")
            return None, None

    def format_volume(self, volume: float) -> str:
        """Format volume numbers in a readable way"""
        if volume is None:
            return "N/A"

        if volume >= 1_000_000_000:
            return f"{volume / 1_000_000_000:.1f}B"
        elif volume >= 1_000_000:
            return f"{volume / 1_000_000:.1f}M"
        elif volume >= 1_000:
            return f"{volume / 1_000:.1f}K"
        else:
            return f"{int(volume)}"

    def create_candlestick_chart(self, data: pd.DataFrame, ticker_info, period: str,
                                 options=None, ema_periods=None, chart_type="candles"):
        if options is None:
            options = []
        if ema_periods is None:
            ema_periods = [20, 50, 100, 200]

        if data.empty:
            return go.Figure().add_annotation(
                text="No data available",
                xref="paper", yref="paper",
                x=0.5, y=0.5, showarrow=False,
                font=dict(size=16)
            )

        # Calculate volume analytics
        avg_volume = self.calculate_average_volume(data)
        current_price, current_volume = self.get_current_price_and_volume(ticker_info['symbol'])

        # Subplots: 2 rows if Volume selected, else just 1 row
        rows = 2 if "volume" in options else 1
        row_heights = [0.75, 0.25] if "volume" in options else [1.0]

        fig = make_subplots(
            rows=rows, cols=1,
            shared_xaxes=True,
            vertical_spacing=0.03,
            row_heights=row_heights
        )

        # --- Price trace (Candles or Line) ---
        if chart_type == "line":
            fig.add_trace(
                go.Scatter(
                    x=data['date'],
                    y=data['close_price'],
                    mode="lines",
                    name="Close",
                    line=dict(width=1.6),
                    showlegend=False
                ),
                row=1, col=1
            )
        else:
            fig.add_trace(
                go.Candlestick(
                    x=data['date'],
                    open=data['open_price'],
                    high=data['high_price'],
                    low=data['low_price'],
                    close=data['close_price'],
                    name="OHLC",
                    increasing_line_color="#00cc00",
                    decreasing_line_color="#cc0000",
                    showlegend=False
                ),
                row=1, col=1
            )

        # --- EMAs (overlay on price pane) ---
        show_emas = ("ema" in options) and len(ema_periods) > 0
        if show_emas:
            # Compute and add EMA lines
            for p in sorted(ema_periods):
                col = f"ema_{p}"
                data[col] = data['close_price'].ewm(span=int(p), adjust=False).mean()
                fig.add_trace(
                    go.Scatter(
                        x=data['date'],
                        y=data[col],
                        mode="lines",
                        name=f"EMA {p}",
                        line=dict(width=1.7, color=EMA_COLORS.get(int(p), "#444")),
                        legendgroup="ema",
                        showlegend=True
                    ),
                    row=1, col=1
                )

        # Conditionally add volume
        if "volume" in options:
            fig.add_trace(
                go.Bar(
                    x=data['date'],
                    y=data['volume'],
                    name="Volume",
                    marker_color="#808080",
                    opacity=0.6,
                    showlegend=False
                ),
                row=2, col=1
            )

        # Enhanced titles with volume analytics
        title = f"{ticker_info['symbol']} - {ticker_info['full_name']}"
        subtitle = f"{ticker_info['sector_name']} | {ticker_info['industry_name']} | {period.upper()}"

        # Volume analytics line
        volume_info_parts = []
        if current_price:
            volume_info_parts.append(f"Current: ${current_price:.2f}")
        if avg_volume:
            volume_info_parts.append(f"Avg Vol: {self.format_volume(avg_volume)}")
        if current_volume:
            volume_info_parts.append(f"Current Vol: {self.format_volume(current_volume)}")

        volume_info = " | ".join(volume_info_parts) if volume_info_parts else ""

        # Axis buffer
        min_price = data['low_price'].min()
        max_price = data['high_price'].max()
        buffer = (max_price - min_price) * 0.05

        # Create title with volume info
        title_text = f"<b>{title}</b><br><sub>{subtitle}</sub>"
        if volume_info:
            title_text += f"<br><sub style='color: #666; font-size: 0.8em;'>{volume_info}</sub>"

        fig.update_layout(
            title=dict(
                text=title_text,
                x=0.01, xanchor="left",
                pad=dict(b=22)  # creates space below subtitle
            ),
            height=550,  # reduced from 700
            plot_bgcolor="white",
            paper_bgcolor="white",
            xaxis_rangeslider_visible=False,
            showlegend=bool(show_emas),  # show legend only when EMAs are visible
            margin=dict(t=GRAPH_TOP_MARGIN, r=20, b=30, l=60)  # reduced bottom margin
        )

        # Axes - hide vertical grid lines and x-axis title
        if "volume" in options:
            fig.update_xaxes(
                title_text="",  # hide x-axis title
                gridcolor="lightgray",
                showgrid=True,  # keep horizontal lines
                row=2, col=1
            )
            fig.update_yaxes(title_text="Volume", gridcolor="lightgray",
                             row=2, col=1, rangemode="tozero")
        else:
            fig.update_xaxes(
                title_text="",  # hide x-axis title
                gridcolor="lightgray",
                showgrid=True,  # keep horizontal lines
                row=1, col=1
            )

        fig.update_yaxes(
            title_text="Price ($)",
            gridcolor="lightgray",
            row=1, col=1,
            range=[min_price - buffer, max_price + buffer],
            fixedrange=False
        )

        # Hide vertical grid lines for all traces
        fig.update_xaxes(showgrid=False)

        # Hide weekends and holidays (non-trading days) by using rangebreaks
        fig.update_xaxes(
            rangebreaks=[
                dict(bounds=["sat", "mon"]),  # hide weekends
                # You can add specific holidays here if needed
                # dict(values=["2023-12-25", "2023-01-01"])  # hide specific dates
            ]
        )

        return fig

    def setup_layout(self):
        self.app.layout = dbc.Container([
            dbc.Row([
                dbc.Col([
                    html.H1(
                        "Stock Price Chart Visualizer",
                        className="text-center mb-3",  # reduced margin
                        style={"color": "#2c3e50", "font-weight": "bold", "font-size": "2rem"}
                    )
                ])
            ]),

            dbc.Row([
                dbc.Col([
                    dbc.Card([
                        dbc.CardBody([
                            html.H5("Search Stock Symbol", className="mb-2"),  # reduced margin
                            dbc.InputGroup([
                                dbc.Input(
                                    id="ticker-input",
                                    placeholder="Enter ticker (e.g., AAPL, MSFT)",
                                    type="text",
                                    style={'text-transform': 'uppercase'}
                                ),
                                dbc.Button("Search", id="search-button", color="primary", n_clicks=0)
                            ])
                        ], className="py-2")  # reduced padding
                    ])
                ], width=8, lg=6, xl=4)  # responsive width with max constraint
            ], className="mb-3", justify="center"),  # center the search box

            dbc.Row([
                dbc.Col([
                    dbc.Alert(id="alert-message", is_open=False, dismissable=True)
                ], width=12)
            ]),

            # Graph wrapper with absolute-positioned +Indicators button, chart type buttons & popovers
            dbc.Row([
                dbc.Col([
                    html.Div(
                        id="graph-wrapper",
                        children=[
                            # Hidden store component for chart type state
                            dcc.Store(id="chart-type", data="candles"),
                            dcc.Loading(children=[dcc.Graph(id="price-chart")], type="default"),

                            # Indicators button (left side)
                            dbc.Button(
                                "+ Indicators",
                                id="indicators-toggle",
                                size="sm",
                                color="secondary",
                                outline=True,
                                className="shadow-sm",
                                n_clicks=0,
                                style={
                                    "position": "absolute",
                                    "top": f"{INDICATORS_BUTTON_TOP_PX}px",
                                    "left": f"{INDICATORS_BUTTON_LEFT_PX}px",
                                    "zIndex": 10,
                                    "padding": "0.25rem 0.5rem",
                                },
                            ),

                            # Chart type buttons (right side)
                            dbc.ButtonGroup([
                                dbc.Button(
                                    "Candle",
                                    id="btn-candle",
                                    size="sm",
                                    color="primary",
                                    outline=False,
                                    className="shadow-sm",
                                    n_clicks=0,
                                    style={"padding": "0.25rem 0.5rem"}
                                ),
                                dbc.Button(
                                    "Line",
                                    id="btn-line",
                                    size="sm",
                                    color="secondary",
                                    outline=True,
                                    className="shadow-sm",
                                    n_clicks=0,
                                    style={"padding": "0.25rem 0.5rem"}
                                ),
                            ],
                                id="chart-type-buttons",
                                style={
                                    "position": "absolute",
                                    "top": f"{CHART_TYPE_BUTTONS_TOP_PX}px",
                                    "right": f"{CHART_TYPE_BUTTONS_RIGHT_PX}px",
                                    "zIndex": 10,
                                }),

                            dbc.Popover(
                                id="indicators-popover",
                                target="indicators-toggle",
                                placement="bottom-start",
                                is_open=False,
                                children=dbc.PopoverBody(
                                    [
                                        html.Div("Chart Indicators", className="fw-semibold mb-2"),

                                        # Indicator options
                                        dcc.Checklist(
                                            id="chart-options",
                                            options=[
                                                {"label": "Volume", "value": "volume"},
                                                {"label": "EMAs", "value": "ema"},
                                            ],
                                            value=[],
                                            inputStyle={"margin-right": "6px"},
                                            labelStyle={"display": "block", "margin-bottom": "6px"},
                                        ),

                                        # EMA selection (conditional display)
                                        html.Div(
                                            id="ema-select-container",
                                            children=[
                                                html.Hr(className="my-2"),
                                                html.Div("EMA Lines", className="fw-semibold mb-1"),
                                                dcc.Checklist(
                                                    id="ema-lines",
                                                    options=[
                                                        {"label": "EMA 20", "value": 20},
                                                        {"label": "EMA 50", "value": 50},
                                                        {"label": "EMA 100", "value": 100},
                                                        {"label": "EMA 200", "value": 200},
                                                    ],
                                                    value=[20, 50, 100, 200],
                                                    inputStyle={"margin-right": "6px"},
                                                    labelStyle={"display": "block", "margin-bottom": "6px"},
                                                )
                                            ],
                                            style={"display": "none"}  # revealed when "Show EMAs" is checked
                                        ),
                                    ]
                                ),
                            ),
                        ],
                        style={"position": "relative"}
                    )
                ], width=12)
            ], className="mb-1"),  # reduced margin to bring time period closer

            # Time period buttons - moved closer to graph
            dbc.Row([
                dbc.Col([
                    dbc.Card([
                        dbc.CardBody([
                            html.H6("Time Period", className="text-center mb-2", style={"font-size": "0.9rem"}),
                            # smaller text
                            dbc.ButtonGroup([
                                dbc.Button("1D", id="btn-1d", color="secondary", outline=True, size="sm"),
                                dbc.Button("5D", id="btn-5d", color="secondary", outline=True, size="sm"),
                                dbc.Button("1M", id="btn-30d", color="secondary", outline=True, size="sm"),
                                dbc.Button("3M", id="btn-90d", color="secondary", outline=True, size="sm"),
                                dbc.Button("1Y", id="btn-1y", color="secondary", outline=True, size="sm"),
                                dbc.Button("5Y", id="btn-5y", color="secondary", outline=True, size="sm"),
                                dbc.Button("Max", id="btn-max", color="secondary", outline=True, size="sm"),
                            ], className="d-flex justify-content-center")
                        ], className="py-2")  # reduced padding
                    ])
                ], width=12)
            ]),
        ], fluid=False, style={"max-width": "1200px"})  # constrain overall width

    def setup_callbacks(self):
        # Toggle indicators popover
        @self.app.callback(
            Output("indicators-popover", "is_open"),
            Input("indicators-toggle", "n_clicks"),
            State("indicators-popover", "is_open"),
            prevent_initial_call=True,
        )
        def toggle_indicators_popover(n, is_open):
            if n:
                return not is_open
            return is_open

        # Handle chart type button clicks and styling
        @self.app.callback(
            [Output("btn-candle", "color"),
             Output("btn-candle", "outline"),
             Output("btn-line", "color"),
             Output("btn-line", "outline"),
             Output("chart-type", "data")],
            [Input("btn-candle", "n_clicks"),
             Input("btn-line", "n_clicks")],
            prevent_initial_call=True,
        )
        def handle_chart_type_buttons(candle_clicks, line_clicks):
            ctx_id = ctx.triggered_id
            if ctx_id == "btn-candle":
                return "primary", False, "secondary", True, "candles"
            elif ctx_id == "btn-line":
                return "secondary", True, "primary", False, "line"
            # Default state
            return "primary", False, "secondary", True, "candles"

        # Reveal/hide the EMA checkboxes only when "Show EMAs" is on
        @self.app.callback(
            Output("ema-select-container", "style"),
            Input("chart-options", "value")
        )
        def toggle_ema_container(values):
            show = values and ("ema" in values)
            return {"display": "block"} if show else {"display": "none"}

        # Main chart update
        @self.app.callback(
            [Output("price-chart", "figure"),
             Output("alert-message", "children"),
             Output("alert-message", "is_open"),
             Output("alert-message", "color")],
            [Input("search-button", "n_clicks"),
             Input("ticker-input", "n_submit"),
             Input("btn-1d", "n_clicks"),
             Input("btn-5d", "n_clicks"),
             Input("btn-30d", "n_clicks"),
             Input("btn-90d", "n_clicks"),
             Input("btn-1y", "n_clicks"),
             Input("btn-5y", "n_clicks"),
             Input("btn-max", "n_clicks"),
             Input("chart-options", "value"),
             Input("ema-lines", "value"),
             Input("chart-type", "data")],
            [State("ticker-input", "value")]
        )
        def update_chart(n_clicks, n_submit, btn1d, btn5d, btn30d, btn90d,
                         btn1y, btn5y, btnmax, chart_options, ema_lines,
                         chart_type, ticker_symbol):
            period = "30d"
            button_map = {
                "btn-1d": "1d", "btn-5d": "5d", "btn-30d": "30d",
                "btn-90d": "90d", "btn-1y": "1y", "btn-5y": "5y", "btn-max": "max"
            }
            if ctx.triggered_id:
                period = button_map.get(ctx.triggered_id, "30d")

            if not ticker_symbol:
                empty_fig = go.Figure().add_annotation(
                    text="Enter a ticker symbol",
                    xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False
                )
                empty_fig.update_layout(
                    height=550,
                    margin=dict(t=GRAPH_TOP_MARGIN, r=20, b=30, l=60)
                )
                empty_fig.update_xaxes(showgrid=False)
                return empty_fig, "", False, "info"

            ticker_info = self.get_ticker_info(ticker_symbol.strip().upper())
            if not ticker_info:
                empty_fig = go.Figure().add_annotation(
                    text=f"Ticker '{ticker_symbol}' not found",
                    xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False
                )
                empty_fig.update_layout(
                    height=550,
                    margin=dict(t=GRAPH_TOP_MARGIN, r=20, b=30, l=60)
                )
                empty_fig.update_xaxes(showgrid=False)
                return empty_fig, f"Ticker '{ticker_symbol}' not found.", True, "warning"

            data = self.get_price_data(ticker_info['ticker_id'], period)
            if data.empty:
                empty_fig = go.Figure().add_annotation(
                    text="No data found",
                    xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False
                )
                empty_fig.update_layout(
                    height=550,
                    margin=dict(t=GRAPH_TOP_MARGIN, r=20, b=30, l=60)
                )
                empty_fig.update_xaxes(showgrid=False)
                return empty_fig, "No price data found.", True, "warning"

            # Normalize chart_type value
            chart_type = chart_type or "candles"

            fig = self.create_candlestick_chart(
                data, ticker_info, period,
                options=(chart_options or []),
                ema_periods=(ema_lines or []),
                chart_type=chart_type
            )
            return fig, "", False, "success"

    def run_server(self, debug=True, port=8052, host="127.0.0.1"):
        self.app.run(debug=debug, port=port, host=host)


def main():
    PriceChartVisualizer().run_server()


if __name__ == "__main__":
    main()