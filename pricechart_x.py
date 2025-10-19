#!/usr/bin/env python3
"""
Price Chart Visualizer - FIXED VERSION
Interactive Dash application for visualizing OHLCV data from the price history database.
"""

import sqlite3
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import dash
from dash import dcc, html, Input, Output, callback, State
import dash_bootstrap_components as dbc
from datetime import datetime, timedelta
import logging
import os

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class PriceChartVisualizer:
    def __init__(self, db_file: str = 'pricehistorydb.db'):
        # Use absolute path to ensure correct database
        self.db_file = os.path.abspath(db_file)

        logger.info(f"=== INITIALIZING PRICE CHART VISUALIZER ===")
        logger.info(f"Database file: {self.db_file}")
        logger.info(f"Database exists: {os.path.exists(self.db_file)}")

        if os.path.exists(self.db_file):
            logger.info(f"Database size: {os.path.getsize(self.db_file):,} bytes")
        else:
            raise FileNotFoundError(f"Database file not found: {self.db_file}")

        # Test database connection immediately
        self._test_database_connection()

        self.app = dash.Dash(__name__, external_stylesheets=[dbc.themes.BOOTSTRAP])
        self.setup_layout()
        self.setup_callbacks()

    def _test_database_connection(self):
        """Test database connection and log what we can access."""
        logger.info("=== TESTING DATABASE CONNECTION ===")
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()

            # Test basic connectivity
            cursor.execute("SELECT COUNT(*) FROM tickers")
            ticker_count = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM ohlcv")
            ohlcv_count = cursor.fetchone()[0]
            logger.info(f"Connection successful: {ticker_count} tickers, {ohlcv_count:,} OHLCV records")

            # Test IAG specifically
            cursor.execute("SELECT ticker_id FROM tickers WHERE symbol = 'IAG'")
            iag_result = cursor.fetchone()
            if iag_result:
                ticker_id = iag_result[0]
                cursor.execute("SELECT COUNT(*) FROM ohlcv WHERE ticker_id = ?", (ticker_id,))
                iag_count = cursor.fetchone()[0]
                logger.info(f"IAG test: ticker_id {ticker_id} has {iag_count} OHLCV records")

                if iag_count > 0:
                    cursor.execute("SELECT MIN(date), MAX(date) FROM ohlcv WHERE ticker_id = ?", (ticker_id,))
                    min_date, max_date = cursor.fetchone()
                    logger.info(f"IAG date range: {min_date} to {max_date}")
            else:
                logger.warning("IAG ticker not found in database")

            conn.close()
            logger.info("=== DATABASE CONNECTION TEST COMPLETED ===")

        except Exception as e:
            logger.error(f"Database connection test failed: {e}")
            raise

    def connect_db(self):
        """Connect to SQLite database with explicit path and settings."""
        conn = sqlite3.connect(self.db_file)
        conn.execute("PRAGMA journal_mode=WAL")  # Enable WAL mode for better concurrency
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def get_ticker_info(self, symbol: str):
        """Get ticker information and verify it exists in database."""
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
        """Get price data for specified ticker and period."""
        logger.info(f"=== GETTING PRICE DATA FOR TICKER_ID {ticker_id} ===")
        try:
            conn = self.connect_db()
            cursor = conn.cursor()

            # Direct count check with explicit logging
            cursor.execute('SELECT COUNT(*) FROM ohlcv WHERE ticker_id = ?', (ticker_id,))
            total_records = cursor.fetchone()[0]
            logger.info(f"Direct COUNT query result: {total_records} records for ticker_id {ticker_id}")

            if total_records == 0:
                logger.warning(f"No OHLCV data found for ticker_id {ticker_id}")

                # Double-check with a different query approach
                cursor.execute('SELECT ticker_id FROM ohlcv WHERE ticker_id = ? LIMIT 1', (ticker_id,))
                exists_check = cursor.fetchone()
                logger.info(f"EXISTS check result: {exists_check}")

                conn.close()
                return pd.DataFrame()

            # Calculate start date based on period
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
            else:  # 'max'
                start_date = datetime(1900, 1, 1)

            start_date_str = start_date.strftime('%Y-%m-%d')
            logger.info(f"Querying data from {start_date_str} onwards")

            # Get the actual data
            cursor.execute('''
                SELECT date, open_price, high_price, low_price, close_price, volume
                FROM ohlcv
                WHERE ticker_id = ? AND date >= ?
                ORDER BY date
            ''', (ticker_id, start_date_str))

            rows = cursor.fetchall()
            logger.info(f"Query returned {len(rows)} rows for period filter")

            if not rows and period != 'max':
                # Try getting recent data without date filter
                logger.info("No data in period, trying recent data without date filter")
                cursor.execute('''
                    SELECT date, open_price, high_price, low_price, close_price, volume
                    FROM ohlcv
                    WHERE ticker_id = ?
                    ORDER BY date DESC
                    LIMIT 100
                ''', (ticker_id,))
                rows = cursor.fetchall()
                logger.info(f"Recent data query returned {len(rows)} rows")

            conn.close()

            if rows:
                # Convert to DataFrame
                data = pd.DataFrame(rows,
                                    columns=['date', 'open_price', 'high_price', 'low_price', 'close_price', 'volume'])
                data['date'] = pd.to_datetime(data['date'])
                data = data.sort_values('date')
                logger.info(f"Successfully created DataFrame with {len(data)} records")
                logger.info(f"Date range: {data['date'].min()} to {data['date'].max()}")
                return data
            else:
                logger.warning(f"No data retrieved for ticker_id {ticker_id}")
                return pd.DataFrame()

        except Exception as e:
            logger.error(f"Error getting price data: {e}")
            import traceback
            logger.error(f"Traceback: {traceback.format_exc()}")
            return pd.DataFrame()

    def create_candlestick_chart(self, data: pd.DataFrame, ticker_info, period: str):
        """Create candlestick chart with volume."""
        if data.empty:
            return go.Figure().add_annotation(
                text="No data available for selected period",
                xref="paper", yref="paper",
                x=0.5, y=0.5, showarrow=False,
                font=dict(size=16)
            )

        # Create subplots with secondary y-axis
        fig = make_subplots(
            rows=2, cols=1,
            shared_xaxes=True,
            vertical_spacing=0.03,
            subplot_titles=('Price', 'Volume'),
            row_width=[0.3, 0.7]
        )

        # Add candlestick chart
        fig.add_trace(
            go.Candlestick(
                x=data['date'],
                open=data['open_price'],
                high=data['high_price'],
                low=data['low_price'],
                close=data['close_price'],
                name='OHLC',
                increasing_line_color='#00ff00',
                decreasing_line_color='#ff0000',
                increasing_fillcolor='#00ff00',
                decreasing_fillcolor='#ff0000'
            ),
            row=1, col=1
        )

        # Add volume bars
        fig.add_trace(
            go.Bar(
                x=data['date'],
                y=data['volume'],
                name='Volume',
                marker_color='#808080',
                opacity=0.6
            ),
            row=2, col=1
        )

        # Update layout
        title = f"{ticker_info['symbol']} - {ticker_info['full_name']}"
        subtitle = f"{ticker_info['sector_name']} | {ticker_info['industry_name']} | {period.upper()}"

        fig.update_layout(
            title=dict(
                text=f"<b>{title}</b><br><sub>{subtitle}</sub>",
                x=0.1,
                font=dict(size=20)
            ),
            xaxis_rangeslider_visible=False,
            height=700,
            showlegend=False,
            plot_bgcolor='white',
            paper_bgcolor='white'
        )

        # Update axes
        fig.update_xaxes(
            title_text="Date",
            gridcolor='lightgray',
            row=2, col=1
        )

        fig.update_yaxes(
            title_text="Price ($)",
            gridcolor='lightgray',
            row=1, col=1
        )

        fig.update_yaxes(
            title_text="Volume",
            gridcolor='lightgray',
            row=2, col=1
        )

        return fig

    def setup_layout(self):
        """Setup the Dash app layout."""
        self.app.layout = dbc.Container([
            dbc.Row([
                dbc.Col([
                    html.H1("Stock Price Chart Visualizer",
                            className="text-center mb-4",
                            style={'color': '#2c3e50', 'font-weight': 'bold'})
                ])
            ]),

            dbc.Row([
                dbc.Col([
                    dbc.Card([
                        dbc.CardBody([
                            html.H5("Search Stock Symbol", className="card-title"),
                            dbc.InputGroup([
                                dbc.Input(
                                    id="ticker-input",
                                    placeholder="Enter ticker symbol (e.g., AAPL, MSFT)",
                                    value="",
                                    type="text",
                                    style={'text-transform': 'uppercase'}
                                ),
                                dbc.Button("Search",
                                           id="search-button",
                                           color="primary",
                                           n_clicks=0)
                            ])
                        ])
                    ])
                ], width=6),

                dbc.Col([
                    dbc.Card([
                        dbc.CardBody([
                            html.H5("Time Period", className="card-title"),
                            dcc.Dropdown(
                                id="period-dropdown",
                                options=[
                                    {'label': '1 Day', 'value': '1d'},
                                    {'label': '5 Days', 'value': '5d'},
                                    {'label': '30 Days', 'value': '30d'},
                                    {'label': '90 Days', 'value': '90d'},
                                    {'label': '1 Year', 'value': '1y'},
                                    {'label': '5 Years', 'value': '5y'},
                                    {'label': 'Max', 'value': 'max'}
                                ],
                                value='30d',
                                clearable=False
                            )
                        ])
                    ])
                ], width=6)
            ], className="mb-4"),

            dbc.Row([
                dbc.Col([
                    dbc.Alert(id="alert-message",
                              is_open=False,
                              dismissable=True,
                              color="info")
                ])
            ]),

            dbc.Row([
                dbc.Col([
                    dcc.Loading(
                        id="loading",
                        children=[dcc.Graph(id="price-chart")],
                        type="default"
                    )
                ])
            ])
        ], fluid=True)

    def setup_callbacks(self):
        """Setup Dash callbacks."""

        @self.app.callback(
            [Output("price-chart", "figure"),
             Output("alert-message", "children"),
             Output("alert-message", "is_open"),
             Output("alert-message", "color")],
            [Input("search-button", "n_clicks"),
             Input("ticker-input", "n_submit"),
             Input("period-dropdown", "value")],
            [State("ticker-input", "value")]
        )
        def update_chart(n_clicks, n_submit, period, ticker_symbol):
            """Update chart based on user input."""
            logger.info(f"=== CALLBACK TRIGGERED ===")
            logger.info(f"Ticker: {ticker_symbol}, Period: {period}")

            if not ticker_symbol or ticker_symbol.strip() == "":
                empty_fig = go.Figure()
                empty_fig.add_annotation(
                    text="Enter a ticker symbol to view price chart",
                    xref="paper", yref="paper",
                    x=0.5, y=0.5, showarrow=False,
                    font=dict(size=16, color="gray")
                )
                empty_fig.update_layout(
                    height=500,
                    plot_bgcolor='white',
                    paper_bgcolor='white'
                )
                return empty_fig, "", False, "info"

            ticker_symbol = ticker_symbol.strip().upper()

            # Get ticker info
            ticker_info = self.get_ticker_info(ticker_symbol)
            if ticker_info is None:
                empty_fig = go.Figure()
                empty_fig.add_annotation(
                    text=f"Ticker '{ticker_symbol}' not found in database",
                    xref="paper", yref="paper",
                    x=0.5, y=0.5, showarrow=False,
                    font=dict(size=16, color="red")
                )
                empty_fig.update_layout(
                    height=500,
                    plot_bgcolor='white',
                    paper_bgcolor='white'
                )
                alert_msg = f"Ticker '{ticker_symbol}' not found in database."
                return empty_fig, alert_msg, True, "warning"

            logger.info(f"Found ticker: {ticker_info['symbol']} (ID: {ticker_info['ticker_id']})")

            # Get price data
            price_data = self.get_price_data(ticker_info['ticker_id'], period)

            if price_data.empty:
                error_msg = f"No price data found for {ticker_symbol}. Check the console logs for detailed debugging information."
                empty_fig = go.Figure()
                empty_fig.add_annotation(
                    text=error_msg,
                    xref="paper", yref="paper",
                    x=0.5, y=0.5, showarrow=False,
                    font=dict(size=14, color="orange")
                )
                empty_fig.update_layout(
                    height=500,
                    plot_bgcolor='white',
                    paper_bgcolor='white'
                )
                return empty_fig, error_msg, True, "warning"

            # Create chart
            fig = self.create_candlestick_chart(price_data, ticker_info, period)

            # Success message
            data_points = len(price_data)
            date_range = f"{price_data['date'].min().strftime('%Y-%m-%d')} to {price_data['date'].max().strftime('%Y-%m-%d')}"
            alert_msg = f"Successfully loaded {data_points} data points for {ticker_symbol} ({date_range})"

            return fig, alert_msg, True, "success"

    def run_server(self, debug=True, port=8050, host='127.0.0.1'):
        """Run the Dash server."""
        logger.info(f"Starting Price Chart Visualizer on http://{host}:{port}")
        self.app.run(debug=debug, port=port, host=host)


def main():
    """Main entry point."""
    try:
        visualizer = PriceChartVisualizer()
        visualizer.run_server()
    except Exception as e:
        logger.error(f"Failed to start visualizer: {e}")
        raise


if __name__ == "__main__":
    main()