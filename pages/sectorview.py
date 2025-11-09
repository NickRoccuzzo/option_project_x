"""
Sector View page - hierarchical navigation of sectors, industries, and tickers
with aggregated bullish/bearish/neutral sentiment analysis, top rank indicators,
and unusual volume highlighting.
"""

import logging
from pathlib import Path
from collections import defaultdict

import dash
import pandas as pd
import numpy as np
import sqlite3
from dash import html, dcc, Input, Output, State, callback_context
import dash_bootstrap_components as dbc

from option_project_x.themes.app_theme import ThemeColors, placeholder_fig
from option_project_x.scripts.utils import make_option_chain_figure, get_full_name

# Configure logging
logger = logging.getLogger(__name__)

# Register page
dash.register_page(__name__, path="/sector-view", name="Sector View")

# Database path
SQLITE_DB_PATH = Path("options.db")

# Month abbreviations
MONTH_NAMES = {
    '01': 'Jan', '02': 'Feb', '03': 'Mar', '04': 'Apr',
    '05': 'May', '06': 'Jun', '07': 'Jul', '08': 'Aug',
    '09': 'Sep', '10': 'Oct', '11': 'Nov', '12': 'Dec'
}


def format_month_display(yyyy_mm: str) -> str:
    """Convert YYYY-MM format to readable month name format."""
    try:
        year, month = yyyy_mm.split('-')
        return f"{MONTH_NAMES.get(month, month)} {year}"
    except (ValueError, AttributeError):
        return str(yyyy_mm)


def load_sector_data() -> pd.DataFrame:
    """
    Load market structure data with sector/industry information.
    Returns DataFrame with ticker, sector, industry, structure, and rank.
    """
    if not SQLITE_DB_PATH.exists():
        logger.warning(f"Database not found at {SQLITE_DB_PATH}")
        return pd.DataFrame()

    try:
        with sqlite3.connect(str(SQLITE_DB_PATH)) as conn:
            df = pd.read_sql_query(
                """
                SELECT
                  ticker AS symbol,
                  sector,
                  industry,
                  structure,
                  final_score,
                  expiration_date
                FROM market_structure_report
                ORDER BY final_score DESC
                """,
                conn
            )
    except Exception as e:
        logger.error(f"Failed to load sector data: {e}")
        return pd.DataFrame()

    if df.empty:
        return df

    # Normalize structure column
    df["structure"] = df["structure"].astype(str).str.strip().str.upper()

    # Compute ranks
    total_n = len(df)
    if total_n > 0:
        ranks = df["final_score"].rank(ascending=False, method="dense").astype(int)
        df["rank"] = ranks
    else:
        df["rank"] = 0

    return df


def load_unusual_volume_data() -> pd.DataFrame:
    """
    Load unusual volume data from database.
    Returns DataFrame with ticker, expiration_date, total_spent, and month columns.
    """
    if not SQLITE_DB_PATH.exists():
        logger.warning(f"Unusual volume database not found at {SQLITE_DB_PATH}")
        return pd.DataFrame()

    try:
        with sqlite3.connect(str(SQLITE_DB_PATH)) as conn:
            df = pd.read_sql_query(
                """
                SELECT
                    ticker,
                    expiration_date,
                    total_spent
                FROM unusual_volume_report
                """,
                conn
            )
    except Exception as e:
        logger.error(f"Failed to load unusual volume data: {e}")
        return pd.DataFrame()

    if df.empty:
        logger.info("No unusual volume data found")
        return df

    # Process dates
    df['expiration_date'] = pd.to_datetime(df['expiration_date'], errors='coerce')
    df = df.dropna(subset=['expiration_date'])

    if df.empty:
        logger.info("No valid expiration dates in unusual volume data")
        return df

    # Compute DTE
    today = np.datetime64(pd.Timestamp.today().normalize(), 'D')
    exp = df['expiration_date'].values.astype('datetime64[D]')
    df['DTE'] = np.busday_count(today, exp)

    # Filter for DTE >= 2
    df = df[df['DTE'] >= 2]

    if df.empty:
        logger.info("No unusual volume data with DTE >= 2")
        return df

    # Extract month (YYYY-MM)
    df['month'] = df['expiration_date'].dt.strftime('%Y-%m')

    # Aggregate total_spent by ticker and month
    df_agg = df.groupby(['ticker', 'month']).agg({
        'total_spent': 'sum'
    }).reset_index()

    logger.info(f"Loaded {len(df)} unusual volume records across {df_agg['ticker'].nunique()} tickers")

    return df_agg


def get_unusual_months() -> list:
    """Get available months from unusual volume data."""
    df = load_unusual_volume_data()
    if df.empty:
        return []

    months = sorted(df['month'].unique())
    return [
        {"label": format_month_display(month), "value": month}
        for month in months
    ]


# [FIX] This function now correctly aggregates for "All Months"
def get_unusual_tickers(selected_month: str = None) -> dict:
    """
    Get dict of tickers with unusual volume.
    If selected_month is None, aggregate across ALL months.
    Returns dict: {ticker: total_spent}
    """
    df = load_unusual_volume_data()  # This is (ticker, month, total_spent)
    if df.empty:
        logger.info("No unusual tickers - empty dataframe")
        return {}

    if selected_month:
        # Case 1: A specific month is selected
        df_filtered = df[df['month'] == selected_month]
        logger.info(f"Found {len(df_filtered)} unusual records for month {selected_month}")
        ticker_dict = dict(zip(df_filtered['ticker'], df_filtered['total_spent']))
    else:
        # Case 2 (FIXED): No month is selected, so aggregate all months
        logger.info("Aggregating unusual volume across all months")
        df_agg_all = df.groupby('ticker').agg({
            'total_spent': 'sum'
        }).reset_index()
        ticker_dict = dict(zip(df_agg_all['ticker'], df_agg_all['total_spent']))

    logger.info(f"Returning {len(ticker_dict)} unusual tickers with total spent")
    return ticker_dict


def calculate_sentiment_scores(df: pd.DataFrame, unusual_tickers: dict = None) -> dict:
    """
    Calculate aggregated sentiment scores for sectors and industries.
    Returns nested dict with metadata including top ranks and unusual volume flags.
    unusual_tickers: dict of {ticker: total_spent}
    """
    if df.empty:
        return {}

    if unusual_tickers is None:
        unusual_tickers = {}

    hierarchy = defaultdict(lambda: defaultdict(lambda: {
        'tickers': [],
        'structures': [],
        'ranks': [],
        'unusual_spent': []
    }))

    # Group data by sector and industry
    for _, row in df.iterrows():
        sector = row['sector']
        industry = row['industry']

        # [FIX] Check for NaN/None and base 'has_unusual' on spend > 0
        ticker_spent = unusual_tickers.get(row['symbol'], 0)
        if ticker_spent is None or pd.isna(ticker_spent):
            ticker_spent = 0

        has_unusual = ticker_spent > 0

        hierarchy[sector][industry]['tickers'].append({
            'symbol': row['symbol'],
            'structure': row['structure'],
            'rank': row['rank'],
            'expiration_date': row['expiration_date'],
            'has_unusual': has_unusual,
            'unusual_spent': ticker_spent
        })
        hierarchy[sector][industry]['structures'].append(row['structure'])
        hierarchy[sector][industry]['ranks'].append(row['rank'])
        if has_unusual:
            hierarchy[sector][industry]['unusual_spent'].append(ticker_spent)

    # Calculate sentiment for each industry
    result = {}
    for sector, industries in hierarchy.items():
        result[sector] = {}
        sector_structures = []
        sector_ranks = []
        sector_unusual_spent = []

        for industry, data in industries.items():
            structures = data['structures']
            ranks = data['ranks']
            unusual_spent = data['unusual_spent']

            # Calculate industry sentiment
            bullish_count = structures.count('BULLISH')
            bearish_count = structures.count('BEARISH')
            total = len(structures)

            if total == 0:
                sentiment = "NEUTRAL"
            elif bullish_count / total >= 0.6:
                sentiment = "BULLISH"
            elif bearish_count / total >= 0.6:
                sentiment = "BEARISH"
            else:
                sentiment = "NEUTRAL"

            avg_rank = sum(ranks) / len(ranks) if ranks else 999
            min_rank = min(ranks) if ranks else 999
            has_top100 = any(r <= 100 for r in ranks)
            total_unusual_spent = sum(unusual_spent) if unusual_spent else 0
            has_unusual = total_unusual_spent > 0

            result[sector][industry] = {
                'tickers': data['tickers'],
                'sentiment': sentiment,
                'avg_rank': avg_rank,
                'min_rank': min_rank,
                'bullish_count': bullish_count,
                'bearish_count': bearish_count,
                'total_count': total,
                'has_top100': has_top100,
                'has_unusual': has_unusual,
                'unusual_spent': total_unusual_spent
            }

            sector_structures.extend(structures)
            sector_ranks.extend(ranks)
            if unusual_spent:
                sector_unusual_spent.extend(unusual_spent)

        # Calculate sector sentiment
        bullish_count = sector_structures.count('BULLISH')
        bearish_count = sector_structures.count('BEARISH')
        total = len(sector_structures)

        if total == 0:
            sector_sentiment = "NEUTRAL"
        elif bullish_count / total >= 0.6:
            sector_sentiment = "BULLISH"
        elif bearish_count / total >= 0.6:
            sector_sentiment = "BEARISH"
        else:
            sector_sentiment = "NEUTRAL"

        sector_avg_rank = sum(sector_ranks) / len(sector_ranks) if sector_ranks else 999
        sector_min_rank = min(sector_ranks) if sector_ranks else 999
        sector_total_unusual_spent = sum(sector_unusual_spent) if sector_unusual_spent else 0
        sector_has_unusual = sector_total_unusual_spent > 0

        result[sector]['_meta'] = {
            'sentiment': sector_sentiment,
            'avg_rank': sector_avg_rank,
            'min_rank': sector_min_rank,
            'bullish_count': bullish_count,
            'bearish_count': bearish_count,
            'total_count': total,
            'has_top100': any(r <= 100 for r in sector_ranks),
            'has_unusual': sector_has_unusual,
            'unusual_spent': sector_total_unusual_spent
        }

    return result


#
# ======================================================
# 🔥 Ultra-tight Money-Bag Outlier Logic
# ======================================================
def get_unusual_intensity(total_spent: float) -> str:
    """
    Ultra-tight scale for true outliers.
    Uses money bag tiers only for extreme activity.
    Everything else stays visually calm.
    """
    if not total_spent or pd.isna(total_spent) or total_spent <= 0:
        return ""

    # 💎 True anomaly zone – should be <0.5% of all data
    if total_spent >= 1_000_000_000:    # $1B+
        return "💰💰💰"
    elif total_spent >= 250_000_000:    # $250M+
        return "💰💰"
    elif total_spent >= 50_000_000:     # $50M+
        return "💰"

    # below $50M → intentionally no symbol (calm baseline)
    return ""


# ======================================================
# 🧭 Recursive Search Logic (Tkinter-Style)
# ======================================================
def filter_sector_data(data, query):
    """
    Filter sectors, industries, and tickers recursively by query text.
    Works with either string or dict-style ticker entries.
    """
    if not query:
        return data

    query = query.lower()
    filtered = {}

    for sector_name, industries in data.items():
        sector_match = query in sector_name.lower()
        new_industries = {}

        for industry_name, tickers in industries.items():
            industry_match = query in industry_name.lower()
            matching_tickers = []

            for t in tickers:
                if isinstance(t, dict):
                    symbol = t.get("symbol", "").lower()
                    fullname = t.get("full_name", "").lower()
                    if query in symbol or query in fullname:
                        matching_tickers.append(t)
                elif isinstance(t, str):
                    if query in t.lower():
                        matching_tickers.append(t)

            # Keep industry if match found or child matches
            if industry_match or matching_tickers:
                new_industries[industry_name] = matching_tickers or tickers

        # Keep sector if it or its children match
        if sector_match or new_industries:
            filtered[sector_name] = new_industries or industries

    return filtered


def get_rank_color(rank: int) -> str:
    """Return color based on rank tier."""
    if rank <= 20:
        return "#2be0b6"
    elif rank <= 40:
        return "#2aa1d4"
    elif rank <= 60:
        return "#55579e"
    elif rank <= 80:
        return "#55689e"
    elif rank <= 100:
        return "#7b8296"
    else:
        return "#888"  # Gray for ranks > 100


def get_sentiment_color(sentiment: str) -> str:
    """Return color for sentiment badge."""
    if sentiment == "BULLISH":
        return ThemeColors.POSITIVE_COLOR
    elif sentiment == "BEARISH":
        return ThemeColors.NEGATIVE_COLOR
    else:
        return "#6c757d"  # Gray for neutral


def create_ticker_row(ticker_data: dict, is_last: bool = False) -> html.Div:
    """Create a single ticker row with rank and unusual indicators."""
    sentiment_color = get_sentiment_color(ticker_data['structure'])
    rank = ticker_data['rank']
    has_unusual = ticker_data.get('has_unusual', False)
    unusual_spent = ticker_data.get('unusual_spent', 0)

    # Get rank color and border
    rank_color = get_rank_color(rank)
    border_style = f"2px solid {rank_color}" if rank <= 100 else "none"

    # Unusual indicator with intensity
    unusual_badge = None
    if has_unusual:
        unusual_money_flow = get_unusual_intensity(unusual_spent)
        unusual_badge = html.Span(unusual_money_flow, style={
            'fontSize': '12px',
            'marginLeft': '5px'
        }, title=f'Unusual Volume: ${unusual_spent:,.0f}')

    return html.Div([
        html.Div([
            html.Span(ticker_data['symbol'], style={
                'fontWeight': 'bold',
                'marginRight': '8px',
                'fontSize': '11px'
            }),
            html.Span(get_full_name(ticker_data['symbol']), style={
                'color': '#aaa',
                'fontSize': '10px',
                'marginRight': '8px'
            }),
            html.Span(ticker_data['structure'], style={
                'backgroundColor': sentiment_color,
                'color': 'white',
                'padding': '1px 6px',
                'borderRadius': '3px',
                'fontSize': '9px',
                'fontWeight': 'bold',
                'marginRight': '6px'
            }),
            html.Span(f"#{rank}", style={
                'color': rank_color,
                'fontSize': '10px',
                'fontWeight': 'bold' if rank <= 100 else 'normal'
            }),
            unusual_badge if has_unusual else html.Span()
        ], style={
            'padding': '4px 10px',
            'borderBottom': '1px solid #444' if not is_last else 'none',
            'borderLeft': border_style,
            'cursor': 'pointer',
            'transition': 'background-color 0.2s'
        }, className='ticker-row', id={'type': 'ticker-row', 'symbol': ticker_data['symbol'], 'expiry': ticker_data['expiration_date']})
    ], style={'marginLeft': '30px'})


def create_industry_section(industry_name: str, industry_data: dict, sector_name: str) -> html.Div:
    """Create an industry collapsible section with indicators."""
    sentiment = industry_data['sentiment']
    sentiment_color = get_sentiment_color(sentiment)
    min_rank = industry_data['min_rank']
    has_top100 = industry_data['has_top100']
    has_unusual = industry_data['has_unusual']
    unusual_spent = industry_data.get('unusual_spent', 0)

    industry_id = f"{sector_name}_{industry_name}".replace(' ', '_').replace('&', 'and')

    # Get rank color for border
    rank_color = get_rank_color(min_rank)
    border_style = f"1px solid {rank_color}" if has_top100 else "1px solid transparent"

    # Indicators
    indicators = []
    if has_top100:
        indicators.append(html.Span(f"★ #{min_rank}", style={
            'color': rank_color,
            'fontSize': '9px',
            'fontWeight': 'bold',
            'marginRight': '6px'
        }))
    if has_unusual:
        unusual_money_flow = get_unusual_intensity(unusual_spent)
        indicators.append(html.Span(unusual_money_flow, style={
            'fontSize': '11px',
            'marginRight': '4px'
        }, title=f'Unusual Volume: ${unusual_spent:,.0f}'))

    ticker_rows = [
        create_ticker_row(ticker, i == len(industry_data['tickers']) - 1)
        for i, ticker in enumerate(industry_data['tickers'])
    ]

    return html.Div([
        html.Div([
            html.Span("▶", id={'type': 'industry-arrow', 'id': industry_id}, style={
                'marginRight': '6px',
                'fontSize': '8px',
                'display': 'inline-block',
                'transition': 'transform 0.2s'
            }),
            html.Span(industry_name.replace('_', ' ').title(), style={
                'fontWeight': '600',
                'fontSize': '9px',
                'marginRight': '8px'
            }),
            html.Span(sentiment, style={
                'backgroundColor': sentiment_color,
                'color': 'white',
                'padding': '1px 5px',
                'borderRadius': '3px',
                'fontSize': '8px',
                'fontWeight': 'bold',
                'marginRight': '6px'
            }),
            *indicators,
            html.Span(f"({industry_data['total_count']})", style={
                'color': '#777',
                'fontSize': '9px'
            })
        ], style={
            'padding': '4px 8px',
            'cursor': 'pointer',
            'backgroundColor': '#3a3a3a',
            'borderRadius': '3px',
            'marginBottom': '2px',
            'border': border_style,
            'transition': 'background-color 0.2s'
        }, className='industry-header', id={'type': 'industry-header', 'id': industry_id}),

        html.Div(ticker_rows, id={'type': 'industry-content', 'id': industry_id}, style={
            'display': 'none',
            'marginTop': '3px',
            'marginBottom': '6px',
            'backgroundColor': '#2a2a2a',
            'borderRadius': '3px',
            'overflow': 'hidden'
        })
    ], style={'marginLeft': '15px', 'marginBottom': '3px'})


def create_sector_section(sector_name: str, sector_data: dict) -> html.Div:
    """Create a sector collapsible section with indicators."""
    meta = sector_data.get('_meta', {})
    sentiment = meta.get('sentiment', 'NEUTRAL')
    sentiment_color = get_sentiment_color(sentiment)
    min_rank = meta.get('min_rank', 999)
    has_top100 = meta.get('has_top100', False)
    has_unusual = meta.get('has_unusual', False)
    unusual_spent = meta.get('unusual_spent', 0)

    sector_id = sector_name.replace(' ', '_').replace('&', 'and')

    # Get rank color for border
    rank_color = get_rank_color(min_rank)
    border_style = f"2px solid {rank_color}" if has_top100 else "1px solid #555"

    # Indicators
    indicators = []
    if has_top100:
        indicators.append(html.Span(f"★ #{min_rank}", style={
            'color': rank_color,
            'fontSize': '10px',
            'fontWeight': 'bold',
            'marginRight': '8px'
        }))
    if has_unusual:
        unusual_money_flow = get_unusual_intensity(unusual_spent)
        indicators.append(html.Span(unusual_money_flow, style={
            'fontSize': '12px',
            'marginRight': '6px'
        }, title=f'Unusual Volume: ${unusual_spent:,.0f}'))

    # Sort industries by avg_rank
    industries = [(k, v) for k, v in sector_data.items() if k != '_meta']
    industries.sort(key=lambda x: x[1]['avg_rank'])

    industry_sections = [
        create_industry_section(ind_name, ind_data, sector_name)
        for ind_name, ind_data in industries
    ]

    return html.Div([
        html.Div([
            html.Span("▶", id={'type': 'sector-arrow', 'id': sector_id}, style={
                'marginRight': '8px',
                'fontSize': '12px',
                'display': 'inline-block',
                'transition': 'transform 0.2s'
            }),
            html.Span(sector_name.replace('_', ' ').title(), style={
                'fontWeight': 'bold',
                'fontSize': '9px',
                'marginRight': '10px'
            }),
            html.Span(sentiment, style={
                'backgroundColor': sentiment_color,
                'color': 'white',
                'padding': '2px 6px',
                'borderRadius': '3px',
                'fontSize': '10px',
                'fontWeight': 'bold',
                'marginRight': '8px'
            }),
            *indicators,
            html.Span(f"({meta.get('total_count', 0)})", style={
                'color': '#888',
                'fontSize': '10px'
            })
        ], style={
            'padding': '5px 10px',
            'cursor': 'pointer',
            'backgroundColor': '#454545',
            'borderRadius': '4px',
            'marginBottom': '5px',
            'border': border_style,
            'transition': 'background-color 0.2s'
        }, className='sector-header', id={'type': 'sector-header', 'id': sector_id}),

        html.Div(industry_sections, id={'type': 'sector-content', 'id': sector_id}, style={
            'display': 'none',
            'marginTop': '5px',
            'marginBottom': '10px'
        })
    ], style={'marginBottom': '8px'})


layout = html.Div([
    # Page header
    html.H2("Sector View", style={
        'textAlign': 'center',
        'color': ThemeColors.TEXT_PRIMARY,
        'marginBottom': '10px',
        'fontSize': '18px'
    }),

    # [NEW] Sector View Report - Replaces the old static html.P
    html.Div(id='sector-view-report', style={
        'fontSize': '11px',
        'marginBottom': '12px',
        'color': ThemeColors.TEXT_PRIMARY,
        'padding': '8px 12px',
        'backgroundColor': 'rgba(52, 152, 219, 0.1)',
        'borderRadius': '4px',
        'border': '1px solid rgba(52, 152, 219, 0.2)',
        'minHeight': '70px' # Added to prevent layout shifts
    }),

    html.Div([
        # Left panel: filters + hierarchy
        html.Div([
            # Filter controls
            html.Div([
                # Search bar
                html.Div([
                    html.Span("Search:", style={
                        'fontSize': '11px',
                        'fontWeight': 'bold',
                        'color': 'white',
                        'marginRight': '8px',
                        'lineHeight': '28px'
                    }),
                    dcc.Input(
                        id='sector-search',
                        type='text',
                        placeholder='Sectors, industries, tickers...',
                        debounce=True,
                        style={
                            'width': '200px',
                            'padding': '4px 8px',
                            'borderRadius': '4px',
                            'border': '1px solid #495057',
                            'backgroundColor': '#495057',
                            'color': 'white',
                            'fontSize': '11px',
                            'height': '28px'
                        }
                    )
                ], style={
                    'display': 'flex',
                    'alignItems': 'center',
                    'marginRight': '10px'
                }),

                # Unusual volume month filter
                html.Div([
                    html.Span("Unusual:", style={
                        'fontSize': '11px',
                        'fontWeight': 'bold',
                        'color': 'white',
                        'marginRight': '6px',
                        'lineHeight': '28px'
                    }),
                    dcc.Dropdown(
                        id='unusual-month-dropdown',
                        options=[],
                        value=None,
                        placeholder='All Months',
                        clearable=True,
                        style={
                            'width': '120px',
                            'fontSize': '11px',
                            'minHeight': '28px'
                        },
                        className='compact-dropdown'
                    )
                ], style={
                    'display': 'flex',
                    'alignItems': 'center'
                })
            ], style={
                'display': 'flex',
                'alignItems': 'center',
                'backgroundColor': '#343a40',
                'padding': '6px 10px',
                'borderRadius': '4px',
                'marginBottom': '12px',
                'border': '1px solid #495057'
            }),

            # Sector hierarchy container
            html.Div(id='sector-hierarchy', style={
                'maxHeight': '650px',
                'overflowY': 'auto',
                'padding': '8px'
            })
        ], className="panel", style={'flex': '0.55', 'paddingRight': '10px'}),

        # Right panel: preview graph
        html.Div([
            html.H3("Preview", style={
                "textAlign": "center",
                "color": ThemeColors.TEXT_PRIMARY,
                "marginBottom": "10px",
                "fontSize": "16px"
            }),
            dcc.Graph(
                id="sector-preview-graph",
                figure=placeholder_fig("Select a ticker on the left"),
                config={"displayModeBar": False}
            )
        ], className="panel", style={"flex": "1", "paddingLeft": "15px"})

    ], style={
        'display': 'flex',
        'flexDirection': 'row',
        'alignItems': 'flex-start',
        'marginTop': '10px'
    }),

], style={'padding': '15px'})


@dash.callback(
    Output('unusual-month-dropdown', 'options'),
    Input('sector-search', 'value')
)
def populate_unusual_months(search_value):
    """Populate unusual volume month dropdown."""
    return get_unusual_months()


# ======================================================
# 📊 Beautiful, Clean Sector View Report
# ======================================================
@dash.callback(
    Output('sector-view-report', 'children'),
    Input('unusual-month-dropdown', 'value')
)
def update_sector_view_report(selected_month: str):
    """
    Generates a dynamic summary report based on unusual volume
    for the selected month, with percentile-based highlighting
    and a minimalist, elegant layout.
    """
    # 1. Load unusual volume data
    df_uv = load_unusual_volume_data()
    if df_uv.empty:
        return html.P("No unusual volume data available.", style={'margin': '0'})

    # 2. Filter by month (or include all)
    month_label = "All Months"
    if selected_month:
        df_uv = df_uv[df_uv['month'] == selected_month]
        month_label = format_month_display(selected_month)

    # 3. Aggregate
    df_report = (
        df_uv.groupby('ticker')
        .agg({'total_spent': 'sum'})
        .reset_index()
        .sort_values('total_spent', ascending=False)
    )

    df_report = df_report[df_report['total_spent'] > 0]
    if df_report.empty:
        return html.P(
            f"No unusual volume found for {month_label}.",
            style={'margin': '0', 'fontStyle': 'italic'}
        )

    # 4. Apply emoji logic
    df_report['fire'] = df_report['total_spent'].apply(get_unusual_intensity)

    # 5. Build summary stats
    total_tickers = len(df_report)
    total_spend_all = df_report['total_spent'].sum()
    top_tickers = df_report.head(3)

    # 6. Top ticker spans
    top_ticker_spans = []
    for i, row in top_tickers.iterrows():
        top_ticker_spans.append(
            html.Span([
                html.Span(f"{row['ticker']}", style={'fontWeight': 'bold', 'color': '#f1f5f9'}),
                f" (${row['total_spent']:,.0f}) ",
                html.Span(row['fire'], style={'fontSize': '13px'})
            ])
        )
        if i < len(top_tickers) - 1:
            top_ticker_spans.append(html.Span(" • ", style={'color': '#64748b'}))

    # 7. Return polished layout
    return html.Div([
        html.Div([
            html.H4("📊 Sector View Report", style={
                "fontSize": "16px",
                "fontWeight": "600",
                "color": "#e2e8f0",
                "marginBottom": "4px"
            }),
            html.P(f"Month: {month_label}", style={
                "fontSize": "12px",
                "color": "#94a3b8",
                "marginTop": "0px",
                "marginBottom": "10px"
            }),
            html.Div([
                html.Span(f"Total Tickers: {total_tickers}", style={"marginRight": "20px"}),
                html.Span(f"Total Volume: ${total_spend_all:,.0f}", style={"marginRight": "20px"}),
            ], style={
                "fontSize": "13px",
                "color": "#cbd5e1",
                "marginBottom": "8px"
            }),
            html.Div([
                html.Span("Top Movers: ", style={"fontWeight": "600", "color": "#f1f5f9"}),
                *top_ticker_spans
            ], style={
                "fontSize": "13px",
                "color": "#e2e8f0"
            }),
            html.Hr(style={
                "borderColor": "#334155",
                "margin": "10px 0 6px 0"
            })
        ], style={
            "backgroundColor": "#1e293b",
            "padding": "12px 18px",
            "borderRadius": "10px",
            "boxShadow": "0 1px 2px rgba(0,0,0,0.35)",
            "marginBottom": "10px"
        })
    ])


@dash.callback(
    Output('sector-hierarchy', 'children'),
    [Input('sector-search', 'value'),
     Input('unusual-month-dropdown', 'value')]
)
def update_hierarchy(search_term: str, unusual_month: str):
    """Build and filter the sector hierarchy with unusual volume highlighting."""
    df = load_sector_data()

    if df.empty:
        return html.Div("No data available", style={
            'textAlign': 'center',
            'padding': '40px',
            'color': '#888'
        })

    # Get unusual tickers for selected month (dict of ticker: total_spent)
    # This now uses the fixed get_unusual_tickers function
    unusual_tickers = {}
    if unusual_month:
        unusual_tickers = get_unusual_tickers(unusual_month)
        logger.info(f"Update hierarchy: {len(unusual_tickers)} unusual tickers for {unusual_month}")
    else:
        # [FIX] We still need to call this to get the "All Months" aggregation
        unusual_tickers = get_unusual_tickers(None)
        logger.info(f"Update hierarchy: {len(unusual_tickers)} unusual tickers for All Months")

    # Filter by search term
    if search_term:
        search_term = search_term.strip().upper()
        df = df[
            df['symbol'].str.upper().str.contains(search_term, na=False) |
            df['sector'].str.upper().str.contains(search_term, na=False) |
            df['industry'].str.upper().str.contains(search_term, na=False)
        ]

    if df.empty:
        return html.Div(f"No results for '{search_term}'", style={
            'textAlign': 'center',
            'padding': '40px',
            'color': '#888'
        })

    # Calculate sentiment scores with unusual volume data
    # This now uses the fixed calculate_sentiment_scores logic
    hierarchy = calculate_sentiment_scores(df, unusual_tickers)

    # Sort sectors by avg_rank
    sectors_sorted = sorted(
        hierarchy.items(),
        key=lambda x: x[1].get('_meta', {}).get('avg_rank', 999)
    )

    # Build sector sections
    sector_sections = [
        create_sector_section(sector_name, sector_data)
        for sector_name, sector_data in sectors_sorted
    ]

    return html.Div(sector_sections)


@dash.callback(
    Output("sector-preview-graph", "figure"),
    Input({"type": "ticker-row", "symbol": dash.ALL, "expiry": dash.ALL}, "n_clicks"),
    prevent_initial_call=True
)
def update_preview_graph(n_clicks_list):
    """Update preview graph when ticker is clicked."""
    ctx = callback_context

    if not ctx.triggered or not any(n_clicks_list):
        return placeholder_fig("Select a ticker on the left")

    # Extract which ticker was clicked
    triggered_id = ctx.triggered[0]["prop_id"].split(".")[0]
    try:
        id_obj = eval(triggered_id)
        symbol = id_obj["symbol"]
        expiry = id_obj["expiry"]
    except Exception as e:
        logger.error(f"Failed to parse ticker info: {e}")
        return placeholder_fig("Unable to read ticker info")

    try:
        fig = make_option_chain_figure(symbol, show_unusual=True, highlight_expiry=expiry)

        # Force fresh autoscale
        fig.update_layout(uirevision=None, autosize=True)
        fig.update_xaxes(autorange=True)
        fig.update_yaxes(autorange=True)

        return fig
    except Exception as e:
        logger.error(f"Failed to build graph for {symbol}: {e}")
        return placeholder_fig(f"Unable to load {symbol}")


# Clientside callback for collapsible sections
dash.clientside_callback(
    """
    function(children) {
        if (!children) return window.dash_clientside.no_update;
        
        setTimeout(() => {
            // Sector headers
            const headers = document.querySelectorAll('.sector-header');
            headers.forEach(header => {
                const newHeader = header.cloneNode(true);
                header.parentNode.replaceChild(newHeader, header);
                
                newHeader.addEventListener('click', function(e) {
                    e.stopPropagation();
                    const headerData = JSON.parse(this.id);
                    const sectorId = headerData.id;
                    
                    const allDivs = document.querySelectorAll('div');
                    let contentDiv = null;
                    allDivs.forEach(div => {
                        try {
                            const divId = JSON.parse(div.id);
                            if (divId.type === 'sector-content' && divId.id === sectorId) {
                                contentDiv = div;
                            }
                        } catch(e) {}
                    });
                    
                    if (contentDiv) {
                        const arrow = this.querySelector('span');
                        if (contentDiv.style.display === 'none' || contentDiv.style.display === '') {
                            contentDiv.style.display = 'block';
                            arrow.style.transform = 'rotate(90deg)';
                        } else {
                            contentDiv.style.display = 'none';
                            arrow.style.transform = 'rotate(0deg)';
                        }
                    }
                });
            });
            
            // Industry headers
            const indHeaders = document.querySelectorAll('.industry-header');
            indHeaders.forEach(header => {
                const newHeader = header.cloneNode(true);
                header.parentNode.replaceChild(newHeader, header);
                
                newHeader.addEventListener('click', function(e) {
                    e.stopPropagation();
                    const headerData = JSON.parse(this.id);
                    const industryId = headerData.id;
                    
                    const allDivs = document.querySelectorAll('div');
                    let contentDiv = null;
                    allDivs.forEach(div => {
                        try {
                            const divId = JSON.parse(div.id);
                            if (divId.type === 'industry-content' && divId.id === industryId) {
                                contentDiv = div;
                            }
                        } catch(e) {}
                    });
                    
                    if (contentDiv) {
                        const arrow = this.querySelector('span');
                        if (contentDiv.style.display === 'none' || contentDiv.style.display === '') {
                            contentDiv.style.display = 'block';
                            arrow.style.transform = 'rotate(90deg)';
                        } else {
                            contentDiv.style.display = 'none';
                            arrow.style.transform = 'rotate(0deg)';
                        }
                    }
                });
            });
            
            // Ticker row hover effects
            const tickerRows = document.querySelectorAll('.ticker-row');
            tickerRows.forEach(row => {
                row.addEventListener('mouseenter', function() {
                    this.style.backgroundColor = '#3a3a3a';
                });
                row.addEventListener('mouseleave', function() {
                    this.style.backgroundColor = 'transparent';
                });
            });
        }, 100);
        
        return window.dash_clientside.no_update;
    }
    """,
    Output('sector-hierarchy', 'data-dummy'),
    Input('sector-hierarchy', 'children')
)