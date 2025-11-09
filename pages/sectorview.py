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
from option_project_x.scripts.utils import make_option_chain_figure, get_full_name, get_last_price_and_change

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
    Load unusual volume data from database with all necessary details.
    Returns DataFrame with ticker, expiration_date, total_spent, side, strike, and month columns.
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
                    total_spent,
                    side,
                    strike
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

    logger.info(f"Loaded {len(df)} unusual volume records")

    return df


def get_unusual_tickers() -> dict:
    """
    Get dict of tickers with unusual volume aggregated across all months.
    Returns dict: {ticker: total_spent}
    """
    df = load_unusual_volume_data()
    if df.empty:
        logger.info("No unusual tickers - empty dataframe")
        return {}

    # Aggregate across all months
    df_agg = df.groupby('ticker').agg({
        'total_spent': 'sum'
    }).reset_index()

    ticker_dict = dict(zip(df_agg['ticker'], df_agg['total_spent']))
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


def get_unusual_intensity(total_spent: float) -> str:
    """
    Ultra-tight scale for true outliers.
    Uses money bag tiers only for extreme activity.
    """
    if not total_spent or pd.isna(total_spent) or total_spent <= 0:
        return ""

    if total_spent >= 1_000_000_000:    # $1B+
        return "💰💰💰"
    elif total_spent >= 250_000_000:    # $250M+
        return "💰💰"
    elif total_spent >= 50_000_000:     # $50M+
        return "💰"
    return ""


def get_rank_color(rank: int) -> str:
    """
    Teal gradient where top 25 are emphasized.
    Top 5 glow brightly, 6–15 slightly dimmer,
    16–25 calm teal, 26–100 muted gray-green.
    """
    if rank <= 5:
        return "#13aaf0"  # elite glow teal
    elif rank <= 15:
        return "#8cceed"  # bright teal (your accent)
    elif rank <= 25:
        return "#b8c7cf"  # calmer teal
    else:
        # Gradually fade to neutral gray-green
        fade = min(rank, 100) / 100
        base_r, base_g, base_b = (43, 224, 182)
        dull_r, dull_g, dull_b = (80, 90, 90)
        r = int(dull_r + (base_r - dull_r) * (1 - fade))
        g = int(dull_g + (base_g - dull_g) * (1 - fade))
        b = int(dull_b + (base_b - dull_b) * (1 - fade))
        return f"rgb({r},{g},{b})"


def get_sentiment_color(sentiment: str) -> str:
    """Return color for sentiment badge."""
    if sentiment == "BULLISH":
        return ThemeColors.POSITIVE_COLOR
    elif sentiment == "BEARISH":
        return ThemeColors.NEGATIVE_COLOR
    else:
        return "#6c757d"


def create_ticker_row(ticker_data: dict, is_last: bool = False) -> html.Div:
    """Create a single ticker row with rank and unusual indicators."""
    sentiment_color = get_sentiment_color(ticker_data['structure'])
    rank = ticker_data['rank']
    has_unusual = ticker_data.get('has_unusual', False)
    unusual_spent = ticker_data.get('unusual_spent', 0)

    rank_color = get_rank_color(rank)
    border_style = f"2px solid {rank_color}" if rank <= 100 else "none"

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

    rank_color = get_rank_color(min_rank)
    border_style = f"1px solid {rank_color}" if has_top100 else "1px solid transparent"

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

    rank_color = get_rank_color(min_rank)
    border_style = f"2px solid {rank_color}" if has_top100 else "1px solid #555"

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
    html.H2("Sector View", style={
        'textAlign': 'center',
        'color': ThemeColors.TEXT_PRIMARY,
        'marginBottom': '10px',
        'fontSize': '18px'
    }),

    html.Div(id='sector-view-report', style={
        'fontSize': '10px',
        'marginBottom': '12px',
        'color': ThemeColors.TEXT_PRIMARY,
        'padding': '8px 12px',
        'backgroundColor': 'rgba(52, 152, 219, 0.1)',
        'borderRadius': '4px',
        'border': '1px solid rgba(52, 152, 219, 0.2)',
        'minHeight': '60px'
    }),

    html.Div([
        html.Div([
            html.Div([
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
                        placeholder='Filter tickers...',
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

            html.Div(id='sector-hierarchy', style={
                'maxHeight': '650px',
                'overflowY': 'auto',
                'padding': '8px'
            })
        ], className="panel", style={'flex': '0.55', 'paddingRight': '10px'}),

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
    Output('sector-view-report', 'children'),
    Input('sector-search', 'value'),  # Changed to only update on page load
    prevent_initial_call=False
)
def update_sector_view_report(_):
    """Generate static summary report grouped by expiration month with expand/collapse behavior."""
    df_uv = load_unusual_volume_data()
    if df_uv.empty:
        return html.P("No unusual volume data available.", style={'margin': '0', 'fontSize': '10px'})

    # Get top 50 flows
    df_report = (
        df_uv.groupby(['ticker', 'side', 'strike', 'month'])
        .agg({'total_spent': 'sum'})
        .reset_index()
        .sort_values('total_spent', ascending=False)
        .head(50)
    )

    if df_report.empty:
        return html.P("No unusual volume found.", style={'margin': '0', 'fontSize': '10px', 'fontStyle': 'italic'})

    total_tickers = df_report['ticker'].nunique()
    total_spend = df_report['total_spent'].sum()
    grouped = df_report.groupby('month')

    # Build expiration boxes (same as before)
    month_boxes = []
    for month, group_df in grouped:
        formatted_month = format_month_display(month)
        flow_rows = []

        for _, row in group_df.iterrows():
            ticker = row['ticker']
            spent = row['total_spent']
            side = row['side'].upper()
            strike = row['strike']
            strike_text = f"${strike:.0f} {side}"
            last_price, _, _, _ = get_last_price_and_change(ticker)

            # Calculate relative distance
            pct_text = ""
            if last_price is not None and last_price > 0:
                diff_pct = ((strike - last_price) / last_price) * 100
                pct_text = f" ({diff_pct:+.0f}%)"
                if strike > last_price:
                    position, position_color = "above", "#32a852"
                elif strike < last_price:
                    position, position_color = "below", "#de3557"
                else:
                    position, position_color = "at", "#888"
            else:
                position, position_color, pct_text = "price N/A", "#888", ""

            # 💜 PUT above current  |  💛 CALL above current
            highlight_style = {}
            if side == "PUT" and position == "above":
                highlight_style = {'backgroundColor': '#6b21a8', 'borderRadius': '3px', 'padding': '1px 4px'}
            elif side == "CALL" and position == "above":
                highlight_style = {'backgroundColor': '#eab308', 'borderRadius': '3px', 'padding': '1px 4px'}

            flow_rows.append(
                html.Div([
                    html.Span(f"• {ticker}", style={'fontWeight': 'bold', 'color': '#e2e8f0', 'marginRight': '6px'}),
                    html.Span(f"(${spent:,.0f})", style={'color': '#94a3b8', 'marginRight': '6px'}),
                    html.Span(strike_text, style={
                        'color': '#32a852' if side == 'CALL' else '#de3557',
                        'fontWeight': '600',
                        'marginRight': '6px',
                        **highlight_style
                    }),
                    html.Span(f"- {position} current{pct_text}", style={'color': position_color, 'fontSize': '9px'})
                ], style={'marginBottom': '3px', 'fontSize': '10px'})
            )

        # Split into 5 columns, 10 per column
        num_cols, per_col = 5, 10
        columns = []
        for i in range(num_cols):
            start, end = i * per_col, (i + 1) * per_col
            column_rows = flow_rows[start:end]
            if not column_rows:
                break
            columns.append(html.Div(column_rows, style={"flex": "1", "padding": "0 4px", "minWidth": "160px"}))

        # Month grid box
        month_boxes.append(
            html.Div([
                html.H5(formatted_month, style={
                    "color": "#38bdf8",
                    "marginBottom": "6px",
                    "fontSize": "12px",
                    "fontWeight": "600",
                    "borderBottom": "1px solid #334155",
                    "paddingBottom": "2px"
                }),
                html.Div(columns, style={
                    "display": "flex",
                    "flexWrap": "wrap",
                    "gap": "6px",
                    "justifyContent": "space-between"
                })
            ], style={
                "backgroundColor": "#0f172a",
                "padding": "8px",
                "borderRadius": "6px",
                "boxShadow": "0 0 4px rgba(0,0,0,0.25)",
                "minWidth": "240px",
                "maxWidth": "300px",
                "minHeight": "180px",
                "overflowY": "auto"
            })
        )

    # --- Minimized by default, expandable report ---
    return html.Div([
        html.Div([
            html.Div([
                html.Span("▶", id="flow-arrow", style={
                    "display": "inline-block",
                    "marginRight": "6px",
                    "transition": "transform 0.25s"
                }),
                html.H4("📊 Largest Flows (Click to Expand)", id="flow-header", style={
                    "fontSize": "14px",
                    "fontWeight": "600",
                    "color": "#e2e8f0",
                    "margin": "0",
                    "cursor": "pointer",
                    "display": "inline-block"
                }),
            ], style={"marginBottom": "8px"}),

            html.Div([
                html.Span(f"Unique Tickers: {total_tickers}", style={"marginRight": "15px", "fontSize": "10px"}),
                html.Span(f"Total Volume: ${total_spend:,.0f}", style={"fontSize": "10px"}),
            ], style={"color": "#cbd5e1", "marginBottom": "8px"}),

            html.Div(month_boxes, id="flow-content", style={
                "display": "none",  # start hidden
                "gridTemplateColumns": "repeat(5, 1fr)",
                "gap": "10px",
                "maxHeight": "700px",
                "overflowY": "auto"
            })
        ], style={
            "backgroundColor": "#1e293b",
            "padding": "10px 14px",
            "borderRadius": "8px",
            "boxShadow": "0 1px 2px rgba(0,0,0,0.35)"
        })
    ])







@dash.callback(
    Output('sector-hierarchy', 'children'),
    Input('sector-search', 'value')
)
def update_hierarchy(search_term: str):
    """Build and filter the sector hierarchy - ticker search only."""
    df = load_sector_data()

    if df.empty:
        return html.Div("No data available", style={
            'textAlign': 'center',
            'padding': '40px',
            'color': '#888'
        })

    # Get unusual tickers (all months aggregated)
    unusual_tickers = get_unusual_tickers()

    # TICKER-ONLY SEARCH FILTER
    filtered_df = df.copy()
    if search_term:
        search_term = search_term.strip().upper()
        # Only filter by ticker symbol (starts with)
        filtered_df = filtered_df[filtered_df['symbol'].str.upper().str.startswith(search_term, na=False)]

    if filtered_df.empty:
        return html.Div(f"No tickers found starting with '{search_term}'", style={
            'textAlign': 'center',
            'padding': '40px',
            'color': '#888'
        })

    # Calculate sentiment scores ONLY for filtered tickers
    hierarchy = calculate_sentiment_scores(filtered_df, unusual_tickers)

    if not hierarchy:
        return html.Div(f"No sectors/industries found for tickers starting with '{search_term}'", style={
            'textAlign': 'center',
            'padding': '40px',
            'color': '#888'
        })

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


# Simplified clientside callback - no cloning to avoid React conflicts
dash.clientside_callback(
    """
    function(children) {
        if (!children) return window.dash_clientside.no_update;

        setTimeout(() => {
            function bindFlowToggle(attempts = 0) {
                const header  = document.getElementById('flow-header');
                const arrow   = document.getElementById('flow-arrow');
                const content = document.getElementById('flow-content');

                if (header && arrow && content && !header.hasAttribute('data-bound')) {
                    header.setAttribute('data-bound', 'true');

                    const handler = function(e) {
                        e.stopPropagation();
                        const hidden =
                            content.style.display === 'none' || content.style.display === '';
                        content.style.display = hidden ? 'grid' : 'none';
                        arrow.textContent = hidden ? '▼' : '▶';
                    };

                    header.addEventListener('click', handler);
                    arrow.addEventListener('click', handler);
                } else if (attempts < 100) {
                    setTimeout(() => bindFlowToggle(attempts + 1), 100);
                }
            }
            bindFlowToggle();
        }, 50);

        return window.dash_clientside.no_update;
    }
    """,
    Output("sector-view-report", "data-flow-bound"),
    Input("sector-view-report", "children")
)

dash.clientside_callback(
    """
    function(children) {
        if (!children) return window.dash_clientside.no_update;

        setTimeout(() => {
            // ---- Sector headers ----
            document.querySelectorAll('.sector-header').forEach(header => {
                if (!header.hasAttribute('data-bound')) {
                    header.setAttribute('data-bound', 'true');
                    header.addEventListener('click', function(e) {
                        e.stopPropagation();
                        const headerData = JSON.parse(this.id);
                        const sectorId = headerData.id;

                        document.querySelectorAll('div').forEach(div => {
                            try {
                                const divId = JSON.parse(div.id);
                                if (divId.type === 'sector-content' && divId.id === sectorId) {
                                    const arrow = this.querySelector('span');
                                    const hidden =
                                        div.style.display === 'none' || div.style.display === '';
                                    div.style.display = hidden ? 'block' : 'none';
                                    if (arrow)
                                        arrow.style.transform = hidden
                                            ? 'rotate(90deg)'
                                            : 'rotate(0deg)';
                                }
                            } catch (err) {}
                        });
                    });
                }
            });

            // ---- Industry headers ----
            document.querySelectorAll('.industry-header').forEach(header => {
                if (!header.hasAttribute('data-bound')) {
                    header.setAttribute('data-bound', 'true');
                    header.addEventListener('click', function(e) {
                        e.stopPropagation();
                        const headerData = JSON.parse(this.id);
                        const industryId = headerData.id;

                        document.querySelectorAll('div').forEach(div => {
                            try {
                                const divId = JSON.parse(div.id);
                                if (divId.type === 'industry-content' && divId.id === industryId) {
                                    const arrow = this.querySelector('span');
                                    const hidden =
                                        div.style.display === 'none' || div.style.display === '';
                                    div.style.display = hidden ? 'block' : 'none';
                                    if (arrow)
                                        arrow.style.transform = hidden
                                            ? 'rotate(90deg)'
                                            : 'rotate(0deg)';
                                }
                            } catch (err) {}
                        });
                    });
                }
            });

            // ---- Hover effects ----
            document.querySelectorAll('.ticker-row').forEach(row => {
                if (!row.hasAttribute('data-hover-bound')) {
                    row.setAttribute('data-hover-bound', 'true');
                    row.addEventListener('mouseenter', () => {
                        row.style.backgroundColor = '#3a3a3a';
                    });
                    row.addEventListener('mouseleave', () => {
                        row.style.backgroundColor = 'transparent';
                    });
                }
            });
        }, 50);

        return window.dash_clientside.no_update;
    }
    """,
    Output("sector-hierarchy", "data-dummy"),
    Input("sector-hierarchy", "children")
)
