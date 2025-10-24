# File: option_project_x/pages/unusual.py
"""
Unusual Volume page - displays options contracts with unusual volume/OI ratios.
Ranked by relative Vol/OI outliers, capital deployed, and strategic positioning.
"""

import logging
from pathlib import Path

import dash
import numpy as np
import pandas as pd
import sqlite3
import yfinance as yf
from dash import html, dcc, Input, Output, State
from dash import dash_table
from dash.dash_table.Format import Format, Group, Scheme, Symbol

from option_project_x.scripts.utils import make_option_chain_figure
from option_project_x.themes.app_theme import (
    UNUSUAL_STYLE_TABLE,
    UNUSUAL_STYLE_CELL,
    UNUSUAL_STYLE_CELL_CONDITIONAL,
    UNUSUAL_STYLE_HEADER,
    UNUSUAL_STYLE_DATA_CONDITIONAL,
    placeholder_fig,
    ThemeColors
)

# Configure logging
logger = logging.getLogger(__name__)

# Register page
dash.register_page(__name__, path='/unusual', name='Unusual Volume')

# Use Path for cross-platform compatibility
SQLITE_DB_PATH = Path('options.db')

# Cache for current prices (avoid repeated API calls)
_PRICE_CACHE = {}


def get_current_price(ticker: str) -> float:
    """
    Get current stock price with caching.

    Args:
        ticker: Stock symbol

    Returns:
        Current price or None if unavailable
    """
    ticker = ticker.upper()

    # Check cache first
    if ticker in _PRICE_CACHE:
        return _PRICE_CACHE[ticker]

    try:
        tkr = yf.Ticker(ticker)
        price = tkr.fast_info.get('last_price')
        if price is None or pd.isna(price):
            price = tkr.fast_info.get('regularMarketPrice')

        if price and not pd.isna(price):
            _PRICE_CACHE[ticker] = float(price)
            return float(price)
    except Exception as e:
        logger.warning(f"Failed to get price for {ticker}: {e}")

    return None


def calculate_vol_oi_ratio(volume: float, oi: float) -> float:
    """
    Calculate volume-to-open-interest ratio safely.

    Args:
        volume: Contract volume
        oi: Open interest

    Returns:
        Vol/OI ratio, or 0.0 if invalid
    """
    if pd.isna(volume) or pd.isna(oi) or oi <= 0:
        return 0.0
    return float(volume) / float(oi)


def calculate_positioning_score(row: pd.Series, current_price: float) -> float:
    """
    Calculate strategic positioning score based on strike vs current price.

    Scoring logic:
    - OTM CALLS (strike > price): +1.5 bonus (bullish conviction)
    - Protective PUTS (strike < price): +1.3 bonus (hedging/bearish)
    - Deep OTM PUTS (strike > price): +1.2 bonus (crash protection/volatility bet)
    - ITM positions: +1.0 (neutral, no bonus)

    Args:
        row: DataFrame row with 'side' and 'strike' columns
        current_price: Current stock price

    Returns:
        Position multiplier (1.0 to 1.5)
    """
    if not current_price or pd.isna(current_price):
        return 1.0

    side = str(row.get('side', '')).upper()
    strike = float(row.get('strike_numeric', 0))

    if strike <= 0:
        return 1.0

    # Calculate moneyness
    pct_from_price = (strike - current_price) / current_price

    if side == 'CALL':
        if strike > current_price:  # OTM calls - bullish bet
            # More bonus for farther OTM (up to 50% bonus)
            otm_bonus = min(abs(pct_from_price) * 2, 0.5)
            return 1.0 + otm_bonus
        else:  # ITM calls - less interesting
            return 1.0

    elif side == 'PUT':
        if strike < current_price:  # OTM puts - protection/bearish
            # Moderate bonus for protective puts
            otm_bonus = min(abs(pct_from_price) * 1.5, 0.3)
            return 1.0 + otm_bonus
        else:  # ITM puts (strike > price) - crash protection
            # Higher bonus for far OTM crash protection
            otm_bonus = min(abs(pct_from_price) * 1.8, 0.4)
            return 1.0 + otm_bonus

    return 1.0


def normalize_to_percentile(series: pd.Series) -> pd.Series:
    """
    Convert values to percentile ranks (0-100).

    Args:
        series: Pandas Series to normalize

    Returns:
        Series with percentile ranks
    """
    return series.rank(pct=True) * 100


def get_unusual_report(top_n: int = 500) -> pd.DataFrame:
    """
    Load unusual volume data from database with advanced ranking.

    Ranking Formula:
    - Vol/OI Percentile (85% weight) - THE key signal of unusual activity
    - Total Spent Percentile (10% weight) - Secondary confirmation, not always high
    - Strategic Positioning (5% weight) - Bonus for smart strike selection

    Smart money often accumulates quietly with modest capital before retail notices.
    Vol/OI ratio is the purest signal of intentional positioning.

    Args:
        top_n: Maximum number of results to return (default 500)

    Returns:
        DataFrame with unusual volume data, ranked by composite score
    """
    if not SQLITE_DB_PATH.exists():
        logger.warning(f"Database not found at {SQLITE_DB_PATH}")
        return pd.DataFrame()

    try:
        with sqlite3.connect(str(SQLITE_DB_PATH)) as conn:
            df = pd.read_sql_query(
                """
                SELECT
                    ticker,
                    expiration_date,
                    side,
                    strike,
                    volume,
                    openInterest,
                    unusualness,
                    total_spent
                FROM unusual_volume_report
                WHERE volume > 0 AND openInterest > 0
                """,
                conn
            )
    except Exception as e:
        logger.error(f"Failed to load unusual volume data: {e}")
        return pd.DataFrame()

    if df.empty:
        return df

    # Store numeric strike for calculations
    df['strike_numeric'] = df['strike'].astype(float)

    # Calculate vol/OI ratio
    df['vol_oi_ratio'] = df.apply(
        lambda row: calculate_vol_oi_ratio(row['volume'], row['openInterest']),
        axis=1
    )

    # Compute DTE (business days)
    df['expiration_date'] = pd.to_datetime(df['expiration_date'])
    today = np.datetime64(pd.Timestamp.today().normalize(), 'D')
    exp = df['expiration_date'].values.astype('datetime64[D]')
    df['DTE'] = np.busday_count(today, exp)

    # Filter: Only future expirations (DTE >= 2)
    df = df[df['DTE'] >= 2].copy()

    if df.empty:
        return df

    # --- STEP 1: Calculate Percentile Ranks (find outliers) ---
    df['vol_oi_percentile'] = normalize_to_percentile(df['vol_oi_ratio'])
    df['spent_percentile'] = normalize_to_percentile(df['total_spent'])

    # --- STEP 2: Get current prices for positioning score ---
    logger.info("Fetching current prices for positioning analysis...")
    unique_tickers = df['ticker'].unique()

    # Batch fetch prices (more efficient)
    for ticker in unique_tickers:
        get_current_price(ticker)

    # Calculate positioning scores
    df['positioning_score'] = df.apply(
        lambda row: calculate_positioning_score(
            row,
            _PRICE_CACHE.get(row['ticker'])
        ),
        axis=1
    )

    # --- STEP 3: Composite Smart Money Score ---
    # Formula: (Vol/OI% * 0.85) + (Spent% * 0.10) + (Positioning * 5)
    # Vol/OI is the TRUE signal - smart money doesn't always deploy huge capital
    # They accumulate quietly, set up long positions before retail notices
    df['smart_money_score'] = (
            (df['vol_oi_percentile'] * 0.85) +  # 85% weight - THE key signal
            (df['spent_percentile'] * 0.10) +  # 10% weight - secondary confirmation
            (df['positioning_score'] * 5)  # 5% weight - strategic bonus
    )

    # --- STEP 4: Sort by composite score ---
    df = df.sort_values('smart_money_score', ascending=False)

    # Limit results
    if top_n:
        df = df.head(top_n)

    # Add rank column for display
    df['rank'] = range(1, len(df) + 1)

    # Format strike with side for display
    df['strike_display'] = df.apply(
        lambda r: f"${r['strike_numeric']:.0f} {r['side'].upper()}",
        axis=1
    )

    # Format expiration date
    df['expiration_date'] = df['expiration_date'].dt.strftime('%Y-%m-%d')

    # Round display columns
    df['vol_oi_display'] = df['vol_oi_ratio'].round(2)
    df['smart_money_display'] = df['smart_money_score'].round(1)

    logger.info(f"Loaded {len(df)} unusual volume events with smart money ranking")
    return df


def layout():
    """Generate the page layout."""
    return html.Div([
        # Instructions
        html.P(
            "★ Smart Money Ranking: Vol/OI outliers (85%) + Capital (10%) + Strategic Positioning (5%). "
            "Vol/OI is the key signal - smart money accumulates quietly before retail notices.",
            style={
                "fontSize": "11px",
                "fontStyle": "italic",
                "marginBottom": "8px",
                "color": ThemeColors.TEXT_PRIMARY,
                "backgroundColor": "rgba(255, 215, 0, 0.1)",
                "padding": "6px 10px",
                "borderRadius": "4px",
                "border": "1px solid rgba(255, 215, 0, 0.3)"
            }
        ),

        html.Div([
            # Left panel: search + table
            html.Div([
                dcc.Input(
                    id='ticker-search',
                    type='text',
                    value='',
                    placeholder='Filter by ticker...',
                    debounce=True,
                    style={
                        'marginBottom': '10px',
                        'width': '250px',
                        'padding': '6px 10px',
                        'borderRadius': '4px',
                        'border': '1px solid #495057',
                        'backgroundColor': '#495057',
                        'color': 'white'
                    }
                ),
                dash_table.DataTable(
                    id='unusual-table',
                    columns=[
                        {'name': '★ Rank', 'id': 'rank'},
                        {'name': 'Score', 'id': 'smart_money_display'},
                        {'name': 'Ticker', 'id': 'ticker'},
                        {'name': 'Expiry', 'id': 'expiration_date'},
                        {'name': 'Strike', 'id': 'strike_display'},
                        {'name': 'Volume', 'id': 'volume'},
                        {'name': 'OI', 'id': 'openInterest'},
                        {'name': 'Vol/OI', 'id': 'vol_oi_display'},
                        {'name': 'DTE', 'id': 'DTE', 'type': 'numeric'},
                        {
                            'name': 'Total Spent',
                            'id': 'total_spent',
                            'type': 'numeric',
                            'format': Format(
                                symbol=Symbol.yes,
                                symbol_prefix='$',
                                group=Group.yes,
                                group_delimiter=',',
                                scheme=Scheme.fixed,
                                precision=0
                            )
                        },
                    ],
                    hidden_columns=[
                        'smart_money_score', 'vol_oi_ratio',
                        'strike_numeric', 'positioning_score'
                    ],
                    data=[],
                    page_size=20,
                    sort_action='native',
                    sort_mode='multi',
                    # Default sort by smart money score
                    sort_by=[
                        {'column_id': 'smart_money_score', 'direction': 'desc'}
                    ],
                    style_table=UNUSUAL_STYLE_TABLE,
                    style_cell={
                        **UNUSUAL_STYLE_CELL,
                        'fontSize': '11px',
                        'padding': '4px 6px'
                    },
                    style_cell_conditional=[
                        *UNUSUAL_STYLE_CELL_CONDITIONAL,
                        {'if': {'column_id': 'rank'}, 'width': '50px', 'fontWeight': 'bold'},
                        {'if': {'column_id': 'smart_money_display'}, 'width': '60px', 'fontWeight': 'bold',
                         'color': '#ffd700'},
                        {'if': {'column_id': 'vol_oi_display'}, 'width': '70px'},
                        {'if': {'column_id': 'expiration_date'}, 'fontSize': '10px'},
                    ],
                    style_header={
                        **UNUSUAL_STYLE_HEADER,
                        'fontSize': '10px',
                        'fontWeight': 'bold'
                    },
                    style_data_conditional=[
                        *UNUSUAL_STYLE_DATA_CONDITIONAL,
                        # Highlight top 20 plays
                        {
                            'if': {'filter_query': '{rank} <= 20'},
                            'backgroundColor': 'rgba(255, 215, 0, 0.25)',
                        },
                        # Highlight top 50 plays
                        {
                            'if': {'filter_query': '{rank} > 20 && {rank} <= 50'},
                            'backgroundColor': 'rgba(40, 167, 69, 0.15)',
                        },
                        # Highlight very high scores
                        {
                            'if': {'filter_query': '{smart_money_display} >= 90'},
                            'fontWeight': 'bold',
                            'color': '#ffd700'
                        },
                    ]
                )
            ],
                className="panel",
                style={'flex': '1', 'paddingRight': '20px'}),

            # Right panel: preview graph
            html.Div([
                html.H3("Ticker Preview", style={
                    'textAlign': 'center',
                    'color': ThemeColors.TEXT_PRIMARY,
                    'marginBottom': '10px',
                    'fontSize': '16px'
                }),
                dcc.Graph(
                    id='unusual-preview-graph',
                    figure=placeholder_fig("Pick a row to see the chain"),
                    config={'displayModeBar': False}
                )
            ],
                className="panel",
                style={'flex': '1', 'paddingLeft': '20px'})
        ],
            style={'display': 'flex', 'alignItems': 'flex-start'}),

    ], style={'padding': '20px'})


@dash.callback(
    Output('unusual-table', 'data'),
    Input('ticker-search', 'value')
)
def update_unusual_data(ticker_search: str) -> list:
    """
    Update table data based on ticker search filter.

    Args:
        ticker_search: Ticker search string

    Returns:
        List of dicts representing filtered table rows
    """
    df = get_unusual_report()

    if df.empty:
        return []

    # Apply search filter
    if ticker_search:
        term = ticker_search.strip().upper()
        df = df[df['ticker'].str.upper().str.contains(term, na=False)]

        # Recompute ranks after filtering
        if not df.empty:
            df['rank'] = range(1, len(df) + 1)

    return df.to_dict('records')


@dash.callback(
    Output('unusual-preview-graph', 'figure'),
    Input('unusual-table', 'active_cell'),
    State('unusual-table', 'data'),
    State('unusual-table', 'page_current'),
    State('unusual-table', 'page_size'),
    prevent_initial_call=True
)
def preview_unusual(active_cell: dict, rows: list, page_current: int, page_size: int):
    """
    Update preview graph when a row is clicked.

    Args:
        active_cell: Dict with 'row' key indicating clicked cell
        rows: Current table data
        page_current: Current page number (0-indexed)
        page_size: Number of rows per page

    Returns:
        Plotly figure showing the option chain with unusual volume
    """
    if not active_cell or not rows:
        return placeholder_fig("Pick a row to see the chain")

    # Calculate absolute row index
    page_current = page_current or 0
    page_size = page_size or 20
    abs_idx = page_current * page_size + active_cell.get('row', 0)

    # Validate index
    if abs_idx < 0 or abs_idx >= len(rows):
        return placeholder_fig("Pick a row to see the chain")

    # Extract ticker
    symbol = rows[abs_idx].get('ticker')
    if not symbol:
        return placeholder_fig("Pick a row to see the chain")

    try:
        # Generate chart with unusual volume annotations
        fig = make_option_chain_figure(symbol, show_unusual=True)
        return fig
    except Exception as e:
        logger.error(f"Failed to generate preview for {symbol}: {e}")
        return placeholder_fig(f"Error loading {symbol}")
