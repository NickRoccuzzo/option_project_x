"""
Sector View page - hierarchical navigation of sectors, industries, and tickers
with aggregated bullish/bearish/neutral sentiment analysis.
"""

import logging
from pathlib import Path
from collections import defaultdict

import dash
import pandas as pd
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


def calculate_sentiment_scores(df: pd.DataFrame) -> dict:
    """
    Calculate aggregated sentiment scores for sectors and industries.
    Returns nested dict: {sector: {industry: {tickers: [], sentiment: str, avg_rank: float}}}
    """
    if df.empty:
        return {}

    hierarchy = defaultdict(lambda: defaultdict(lambda: {
        'tickers': [],
        'structures': [],
        'ranks': []
    }))

    # Group data by sector and industry
    for _, row in df.iterrows():
        sector = row['sector']
        industry = row['industry']

        hierarchy[sector][industry]['tickers'].append({
            'symbol': row['symbol'],
            'structure': row['structure'],
            'rank': row['rank'],
            'expiration_date': row['expiration_date']
        })
        hierarchy[sector][industry]['structures'].append(row['structure'])
        hierarchy[sector][industry]['ranks'].append(row['rank'])

    # Calculate sentiment for each industry
    result = {}
    for sector, industries in hierarchy.items():
        result[sector] = {}
        sector_structures = []
        sector_ranks = []

        for industry, data in industries.items():
            structures = data['structures']
            ranks = data['ranks']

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

            result[sector][industry] = {
                'tickers': data['tickers'],
                'sentiment': sentiment,
                'avg_rank': avg_rank,
                'bullish_count': bullish_count,
                'bearish_count': bearish_count,
                'total_count': total
            }

            sector_structures.extend(structures)
            sector_ranks.extend(ranks)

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

        result[sector]['_meta'] = {
            'sentiment': sector_sentiment,
            'avg_rank': sector_avg_rank,
            'bullish_count': bullish_count,
            'bearish_count': bearish_count,
            'total_count': total
        }

    return result


def get_sentiment_color(sentiment: str) -> str:
    """Return color for sentiment badge."""
    if sentiment == "BULLISH":
        return ThemeColors.POSITIVE_COLOR
    elif sentiment == "BEARISH":
        return ThemeColors.NEGATIVE_COLOR
    else:
        return "#6c757d"  # Gray for neutral


def create_ticker_row(ticker_data: dict, is_last: bool = False) -> html.Div:
    """Create a single ticker row."""
    sentiment_color = get_sentiment_color(ticker_data['structure'])

    return html.Div([
        html.Div([
            html.Span(ticker_data['symbol'], style={
                'fontWeight': 'bold',
                'marginRight': '10px',
                'fontSize': '13px'
            }),
            html.Span(get_full_name(ticker_data['symbol']), style={
                'color': '#aaa',
                'fontSize': '11px',
                'marginRight': '10px'
            }),
            html.Span(ticker_data['structure'], style={
                'backgroundColor': sentiment_color,
                'color': 'white',
                'padding': '2px 8px',
                'borderRadius': '3px',
                'fontSize': '10px',
                'fontWeight': 'bold',
                'marginRight': '10px'
            }),
            html.Span(f"Rank #{ticker_data['rank']}", style={
                'color': '#888',
                'fontSize': '11px'
            })
        ], style={
            'padding': '8px 15px',
            'borderBottom': '1px solid #444' if not is_last else 'none',
            'cursor': 'pointer',
            'transition': 'background-color 0.2s'
        }, className='ticker-row', id={'type': 'ticker-row', 'symbol': ticker_data['symbol'], 'expiry': ticker_data['expiration_date']})
    ], style={'marginLeft': '40px'})


def create_industry_section(industry_name: str, industry_data: dict, sector_name: str) -> html.Div:
    """Create an industry collapsible section."""
    sentiment = industry_data['sentiment']
    sentiment_color = get_sentiment_color(sentiment)
    avg_rank = industry_data['avg_rank']

    industry_id = f"{sector_name}_{industry_name}".replace(' ', '_').replace('&', 'and')

    ticker_rows = [
        create_ticker_row(ticker, i == len(industry_data['tickers']) - 1)
        for i, ticker in enumerate(industry_data['tickers'])
    ]

    return html.Div([
        html.Div([
            html.Span("▶", id={'type': 'industry-arrow', 'id': industry_id}, style={
                'marginRight': '8px',
                'fontSize': '12px',
                'display': 'inline-block',
                'transition': 'transform 0.2s'
            }),
            html.Span(industry_name.replace('_', ' ').title(), style={
                'fontWeight': '600',
                'fontSize': '14px',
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
            html.Span(f"Avg Rank: {avg_rank:.0f}", style={
                'color': '#999',
                'fontSize': '11px',
                'marginRight': '8px'
            }),
            html.Span(f"({industry_data['total_count']} tickers)", style={
                'color': '#777',
                'fontSize': '10px'
            })
        ], style={
            'padding': '10px 15px',
            'cursor': 'pointer',
            'backgroundColor': '#3a3a3a',
            'borderRadius': '4px',
            'marginBottom': '5px',
            'transition': 'background-color 0.2s'
        }, className='industry-header', id={'type': 'industry-header', 'id': industry_id}),

        html.Div(ticker_rows, id={'type': 'industry-content', 'id': industry_id}, style={
            'display': 'none',
            'marginTop': '5px',
            'marginBottom': '10px',
            'backgroundColor': '#2a2a2a',
            'borderRadius': '4px',
            'overflow': 'hidden'
        })
    ], style={'marginLeft': '20px', 'marginBottom': '8px'})


def create_sector_section(sector_name: str, sector_data: dict) -> html.Div:
    """Create a sector collapsible section."""
    meta = sector_data.get('_meta', {})
    sentiment = meta.get('sentiment', 'NEUTRAL')
    sentiment_color = get_sentiment_color(sentiment)
    avg_rank = meta.get('avg_rank', 999)

    sector_id = sector_name.replace(' ', '_').replace('&', 'and')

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
                'marginRight': '10px',
                'fontSize': '14px',
                'display': 'inline-block',
                'transition': 'transform 0.2s'
            }),
            html.Span(sector_name.replace('_', ' ').title(), style={
                'fontWeight': 'bold',
                'fontSize': '16px',
                'marginRight': '12px'
            }),
            html.Span(sentiment, style={
                'backgroundColor': sentiment_color,
                'color': 'white',
                'padding': '3px 8px',
                'borderRadius': '4px',
                'fontSize': '11px',
                'fontWeight': 'bold',
                'marginRight': '10px'
            }),
            html.Span(f"Avg Rank: {avg_rank:.0f}", style={
                'color': '#aaa',
                'fontSize': '12px',
                'marginRight': '10px'
            }),
            html.Span(f"({meta.get('total_count', 0)} tickers)", style={
                'color': '#888',
                'fontSize': '11px'
            })
        ], style={
            'padding': '15px 20px',
            'cursor': 'pointer',
            'backgroundColor': '#454545',
            'borderRadius': '6px',
            'marginBottom': '8px',
            'border': '1px solid #555',
            'transition': 'background-color 0.2s'
        }, className='sector-header', id={'type': 'sector-header', 'id': sector_id}),

        html.Div(industry_sections, id={'type': 'sector-content', 'id': sector_id}, style={
            'display': 'none',
            'marginTop': '8px',
            'marginBottom': '15px'
        })
    ], style={'marginBottom': '12px'})


layout = html.Div([
    # Page header
    html.H2("Sector View", style={
        'textAlign': 'center',
        'color': ThemeColors.TEXT_PRIMARY,
        'marginBottom': '15px'
    }),

    html.P(
        "Hierarchical view of market structure by sector, industry, and ticker. "
        "Sentiment is calculated based on the majority structure within each grouping.",
        style={
            'fontSize': '11px',
            'fontStyle': 'italic',
            'marginBottom': '15px',
            'color': ThemeColors.TEXT_PRIMARY,
            'textAlign': 'center',
            'padding': '6px 10px',
            'backgroundColor': 'rgba(52, 152, 219, 0.1)',
            'borderRadius': '4px',
            'border': '1px solid rgba(52, 152, 219, 0.2)'
        }
    ),

    html.Div([
        # Left panel: search + hierarchy
        html.Div([
            # Search bar
            html.Div([
                html.Span("Search:", style={
                    'fontSize': '11px',
                    'fontWeight': 'bold',
                    'color': 'white',
                    'marginRight': '10px',
                    'lineHeight': '32px'
                }),
                dcc.Input(
                    id='sector-search',
                    type='text',
                    placeholder='Search sectors, industries, or tickers...',
                    debounce=True,
                    style={
                        'width': '400px',
                        'padding': '6px 12px',
                        'borderRadius': '4px',
                        'border': '1px solid #495057',
                        'backgroundColor': '#495057',
                        'color': 'white',
                        'fontSize': '12px'
                    }
                )
            ], style={
                'display': 'flex',
                'alignItems': 'center',
                'backgroundColor': '#343a40',
                'padding': '10px 15px',
                'borderRadius': '4px',
                'marginBottom': '20px',
                'border': '1px solid #495057'
            }),

            # Sector hierarchy container
            html.Div(id='sector-hierarchy', style={
                'maxHeight': '600px',
                'overflowY': 'auto',
                'padding': '10px'
            })
        ], className="panel", style={'flex': '1', 'paddingRight': '15px'}),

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
        'marginTop': '15px'
    }),

    # Hidden div to store clicked ticker info
    dcc.Store(id='clicked-ticker-store')

], style={'padding': '15px'})


@dash.callback(
    Output('sector-hierarchy', 'children'),
    Input('sector-search', 'value')
)
def update_hierarchy(search_term: str):
    """Build and filter the sector hierarchy."""
    df = load_sector_data()

    if df.empty:
        return html.Div("No data available", style={
            'textAlign': 'center',
            'padding': '40px',
            'color': '#888'
        })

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

    # Calculate sentiment scores
    hierarchy = calculate_sentiment_scores(df)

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
    ctx = callback_context

    if not ctx.triggered or not any(n_clicks_list):
        # No clicks yet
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
        return make_option_chain_figure(symbol, expiry)
    except Exception as e:
        logger.error(f"Failed to build graph for {symbol}: {e}")
        return placeholder_fig("Unable to load option chain preview")


# Clientside callback for collapsible sections (more responsive)
dash.clientside_callback(
    """
    function(children) {
        if (!children) return window.dash_clientside.no_update;
        
        setTimeout(() => {
            // Get all sector headers and toggle their content
            const headers = document.querySelectorAll('.sector-header');
            headers.forEach(header => {
                // Remove existing listeners
                const newHeader = header.cloneNode(true);
                header.parentNode.replaceChild(newHeader, header);
                
                newHeader.addEventListener('click', function(e) {
                    e.stopPropagation();
                    const headerData = JSON.parse(this.id);
                    const sectorId = headerData.id;
                    
                    // Find matching content div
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
                // Remove existing listeners
                const newHeader = header.cloneNode(true);
                header.parentNode.replaceChild(newHeader, header);
                
                newHeader.addEventListener('click', function(e) {
                    e.stopPropagation();
                    const headerData = JSON.parse(this.id);
                    const industryId = headerData.id;
                    
                    // Find matching content div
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
            
            // Ticker rows hover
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