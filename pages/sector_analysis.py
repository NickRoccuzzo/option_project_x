"""
Simplified Sector Analysis - Shows which sectors/industries are most bullish or bearish
based on Top Plays rankings and unusual volume activity.
"""

import logging
from pathlib import Path
import sqlite3
import pandas as pd
import numpy as np
import dash
from dash import html, dcc, dash_table, Input, Output, State
import plotly.express as px

from option_project_x.themes.app_theme import (
    TABLE_STYLE_CELL,
    TABLE_STYLE_HEADER,
    TABLE_STYLE_TABLE,
    placeholder_fig,
    ThemeColors
)
from option_project_x.scripts.utils import make_option_chain_figure

# Configure logging
logger = logging.getLogger(__name__)

# Register page
dash.register_page(__name__, path="/sector-analysis", name="Sector Analysis")

# Database path
SQLITE_DB_PATH = Path("options.db")

# Month abbreviations
MONTH_NAMES = {
    '01': 'Jan', '02': 'Feb', '03': 'Mar', '04': 'Apr',
    '05': 'May', '06': 'Jun', '07': 'Jul', '08': 'Aug',
    '09': 'Sep', '10': 'Oct', '11': 'Nov', '12': 'Dec'
}


def format_month_display(yyyy_mm: str) -> str:
    """Convert YYYY-MM format to readable month name."""
    try:
        year, month = yyyy_mm.split('-')
        return f"{MONTH_NAMES.get(month, month)} {year}"
    except:
        return str(yyyy_mm)


def get_month_options() -> list:
    """Get available months for dropdown."""
    if not SQLITE_DB_PATH.exists():
        return []

    try:
        with sqlite3.connect(str(SQLITE_DB_PATH)) as conn:
            df = pd.read_sql_query(
                "SELECT DISTINCT substr(expiration_date, 1, 7) as month FROM market_structure_report ORDER BY month",
                conn
            )

        options = []
        for month in df['month'].dropna():
            readable = format_month_display(month)
            options.append({"label": readable, "value": month})
        return options
    except Exception as e:
        logger.error(f"Failed to load month options: {e}")
        return []


def load_top_plays_by_sector(selected_month: str = None) -> pd.DataFrame:
    """Load market structure data aggregated by sector/industry."""
    if not SQLITE_DB_PATH.exists():
        return pd.DataFrame()

    try:
        with sqlite3.connect(str(SQLITE_DB_PATH)) as conn:
            query = """
            SELECT
                sector,
                industry,
                ticker AS symbol,
                expiration_date,
                structure,
                final_score,
                pairedness
            FROM market_structure_report
            WHERE sector IS NOT NULL AND industry IS NOT NULL
            """

            params = []
            if selected_month:
                query += " AND substr(expiration_date, 1, 7) = ?"
                params.append(selected_month)

            df = pd.read_sql_query(query, conn, params=params)

        if df.empty:
            return df

        # Normalize structure
        df['structure'] = df['structure'].str.strip().str.upper()

        return df
    except Exception as e:
        logger.error(f"Failed to load top plays: {e}")
        return pd.DataFrame()


def load_unusual_volume_by_sector(selected_month: str = None) -> pd.DataFrame:
    """Load unusual volume data aggregated by sector/industry."""
    if not SQLITE_DB_PATH.exists():
        return pd.DataFrame()

    try:
        with sqlite3.connect(str(SQLITE_DB_PATH)) as conn:
            # Join unusual volume with market structure to get sector/industry
            query = """
            SELECT
                ms.sector,
                ms.industry,
                uv.ticker,
                uv.side,
                CAST(uv.total_spent AS REAL) as total_spent,
                CAST(uv.volume AS REAL) as volume
            FROM unusual_volume_report uv
            JOIN market_structure_report ms ON uv.ticker = ms.ticker
            WHERE ms.sector IS NOT NULL 
              AND ms.industry IS NOT NULL
              AND uv.total_spent > 0
            """

            params = []
            if selected_month:
                query += " AND substr(uv.expiration_date, 1, 7) = ?"
                params.append(selected_month)

            df = pd.read_sql_query(query, conn, params=params)

        if df.empty:
            return df

        # Normalize side
        df['side'] = df['side'].str.strip().str.upper()

        return df
    except Exception as e:
        logger.error(f"Failed to load unusual volume: {e}")
        return pd.DataFrame()


def calculate_sector_sentiment(top_plays_df: pd.DataFrame, unusual_df: pd.DataFrame, level: str = "sector") -> pd.DataFrame:
    """
    Calculate bullish/bearish sentiment for sectors or industries.

    Args:
        top_plays_df: Top plays market structure data
        unusual_df: Unusual volume data
        level: "sector" or "industry"
    """
    results = []

    # Group by sector or industry
    if level == "sector":
        groups = top_plays_df.groupby('sector')
        unusual_groups = unusual_df.groupby('sector') if not unusual_df.empty else None
    else:  # industry
        groups = top_plays_df.groupby(['sector', 'industry'])
        unusual_groups = unusual_df.groupby(['sector', 'industry']) if not unusual_df.empty else None

    for group_key, group_data in groups:
        # Basic stats from Top Plays
        total_tickers = len(group_data)
        bullish_count = len(group_data[group_data['structure'] == 'BULLISH'])
        bearish_count = len(group_data[group_data['structure'] == 'BEARISH'])
        avg_score = group_data['final_score'].mean()
        avg_pairedness = group_data['pairedness'].mean()

        # Calculate Top Plays sentiment (BULLISH structure = bullish)
        if bullish_count + bearish_count > 0:
            top_plays_bullish_pct = (bullish_count / (bullish_count + bearish_count)) * 100
        else:
            top_plays_bullish_pct = 50.0

        # Get unusual volume stats
        call_flow = 0
        put_flow = 0
        unusual_tickers = 0

        if unusual_groups is not None:
            try:
                unusual_data = unusual_groups.get_group(group_key)
                unusual_tickers = unusual_data['ticker'].nunique()
                call_flow = unusual_data[unusual_data['side'] == 'CALL']['total_spent'].sum()
                put_flow = unusual_data[unusual_data['side'] == 'PUT']['total_spent'].sum()
            except KeyError:
                pass  # No unusual volume for this group

        # Calculate unusual volume sentiment (CALL flow = bullish)
        total_unusual_flow = call_flow + put_flow
        if total_unusual_flow > 0:
            unusual_bullish_pct = (call_flow / total_unusual_flow) * 100
        else:
            unusual_bullish_pct = 50.0

        # Combined sentiment (weighted average)
        # Give more weight to unusual volume if significant money is involved
        if total_unusual_flow > 100000:  # Over $100k
            weight_unusual = 0.6
            weight_top_plays = 0.4
        else:
            weight_unusual = 0.3
            weight_top_plays = 0.7

        combined_bullish_pct = (
            top_plays_bullish_pct * weight_top_plays +
            unusual_bullish_pct * weight_unusual
        )

        # Apply ticker count normalization to avoid small-sample bias
        # Sectors with more tickers get a confidence boost
        confidence_factor = min(1.0, total_tickers / 10.0)  # Max confidence at 10+ tickers

        # If we have low confidence (few tickers), pull toward neutral (50%)
        combined_bullish_pct = (
            combined_bullish_pct * confidence_factor +
            50.0 * (1 - confidence_factor)
        )

        # Determine overall sentiment
        # Higher percentage = more bullish
        if combined_bullish_pct >= 70:
            sentiment = "BULLISH"
        elif combined_bullish_pct >= 55:
            sentiment = "SLIGHTLY BULLISH"
        elif combined_bullish_pct >= 45:
            sentiment = "NEUTRAL"
        elif combined_bullish_pct >= 30:
            sentiment = "SLIGHTLY BEARISH"
        else:
            sentiment = "BEARISH"

        # Build result
        if level == "sector":
            result = {
                'sector': group_key,
                'total_tickers': total_tickers,
                'bullish_tickers': bullish_count,
                'bearish_tickers': bearish_count,
                'avg_score': round(avg_score, 2),
                'avg_pairedness': round(avg_pairedness, 2),
                'unusual_tickers': unusual_tickers,
                'call_flow': call_flow,
                'put_flow': put_flow,
                'total_flow': total_unusual_flow,
                'top_plays_bullish_pct': round(top_plays_bullish_pct, 1),
                'unusual_bullish_pct': round(unusual_bullish_pct, 1),
                'combined_bullish_pct': round(combined_bullish_pct, 1),
                'sentiment': sentiment
            }
        else:  # industry
            result = {
                'sector': group_key[0],
                'industry': group_key[1],
                'total_tickers': total_tickers,
                'bullish_tickers': bullish_count,
                'bearish_tickers': bearish_count,
                'avg_score': round(avg_score, 2),
                'avg_pairedness': round(avg_pairedness, 2),
                'unusual_tickers': unusual_tickers,
                'call_flow': call_flow,
                'put_flow': put_flow,
                'total_flow': total_unusual_flow,
                'top_plays_bullish_pct': round(top_plays_bullish_pct, 1),
                'unusual_bullish_pct': round(unusual_bullish_pct, 1),
                'combined_bullish_pct': round(combined_bullish_pct, 1),
                'sentiment': sentiment
            }

        results.append(result)

    df = pd.DataFrame(results)

    # Sort by combined sentiment (most bullish first)
    df = df.sort_values('combined_bullish_pct', ascending=False)

    return df


def get_tickers_for_selection(top_plays_df: pd.DataFrame, unusual_df: pd.DataFrame,
                               sector: str = None, industry: str = None) -> pd.DataFrame:
    """Get detailed ticker information for a selected sector/industry."""

    # Filter top plays data
    filtered = top_plays_df.copy()
    if sector:
        filtered = filtered[filtered['sector'] == sector]
    if industry:
        filtered = filtered[filtered['industry'] == industry]

    if filtered.empty:
        return pd.DataFrame()

    # Aggregate by ticker (in case multiple expirations)
    ticker_stats = filtered.groupby('symbol').agg({
        'final_score': 'mean',
        'pairedness': 'mean',
        'structure': lambda x: x.mode()[0] if len(x.mode()) > 0 else 'NEUTRAL',
        'expiration_date': 'first'  # Keep first expiration for chain view
    }).reset_index()

    # Add unusual volume data if available
    if not unusual_df.empty:
        unusual_filtered = unusual_df.copy()
        if sector:
            unusual_filtered = unusual_filtered[unusual_filtered['sector'] == sector]
        if industry:
            unusual_filtered = unusual_filtered[unusual_filtered['industry'] == industry]

        unusual_stats = unusual_filtered.groupby('ticker').agg({
            'total_spent': 'sum',
            'side': lambda x: 'CALL' if (x == 'CALL').sum() > (x == 'PUT').sum() else 'PUT'
        }).reset_index()
        unusual_stats.columns = ['symbol', 'unusual_flow', 'unusual_direction']

        ticker_stats = ticker_stats.merge(unusual_stats, on='symbol', how='left')
        ticker_stats['unusual_flow'] = ticker_stats['unusual_flow'].fillna(0)
        ticker_stats['unusual_direction'] = ticker_stats['unusual_direction'].fillna('NONE')
    else:
        ticker_stats['unusual_flow'] = 0
        ticker_stats['unusual_direction'] = 'NONE'

    # Round values
    ticker_stats['final_score'] = ticker_stats['final_score'].round(2)
    ticker_stats['pairedness'] = ticker_stats['pairedness'].round(2)
    ticker_stats['unusual_flow'] = ticker_stats['unusual_flow'].round(0)

    # Sort by score
    ticker_stats = ticker_stats.sort_values('final_score', ascending=False)

    return ticker_stats


# Layout
layout = html.Div([
    # Header
    html.Div([
        html.H2("Sector & Industry Analysis", style={
            "textAlign": "center",
            "color": ThemeColors.TEXT_PRIMARY,
            "marginBottom": "5px",
            "fontSize": "20px"
        }),
        html.P(
            "Bullish/Bearish sentiment by sector and industry based on Top Plays rankings and unusual volume flow",
            style={
                "fontSize": "11px",
                "fontStyle": "italic",
                "marginBottom": "15px",
                "color": ThemeColors.TEXT_PRIMARY,
                "textAlign": "center",
                "padding": "6px 10px",
                "backgroundColor": "rgba(52, 152, 219, 0.1)",
                "borderRadius": "4px",
                "border": "1px solid rgba(52, 152, 219, 0.2)"
            }
        )
    ]),

    # Controls
    html.Div([
        # Month filter
        html.Div([
            html.Span("Month:", style={
                "fontSize": "11px",
                "fontWeight": "bold",
                "color": "white",
                "marginRight": "8px",
                "lineHeight": "28px"
            }),
            dcc.Dropdown(
                id="sector-month-dropdown",
                options=get_month_options(),
                value=None,
                placeholder="All Months",
                clearable=True,
                style={
                    "width": "140px",
                    "fontSize": "11px",
                    "minHeight": "28px"
                },
                className="compact-dropdown"
            )
        ], style={
            "display": "flex",
            "alignItems": "center",
            "marginRight": "20px"
        }),

        # View toggle
        html.Div([
            html.Span("View:", style={
                "fontSize": "11px",
                "fontWeight": "bold",
                "color": "white",
                "marginRight": "8px",
                "lineHeight": "28px"
            }),
            dcc.RadioItems(
                id="view-toggle",
                options=[
                    {"label": " Sectors", "value": "sectors"},
                    {"label": " Industries", "value": "industries"}
                ],
                value="sectors",
                inline=True,
                inputStyle={"marginRight": "4px", "marginLeft": "8px"},
                labelStyle={
                    "marginRight": "15px",
                    "fontSize": "11px",
                    "color": "white"
                }
            )
        ], style={
            "display": "flex",
            "alignItems": "center"
        })
    ], style={
        "display": "flex",
        "alignItems": "center",
        "backgroundColor": "#343a40",
        "padding": "8px 12px",
        "borderRadius": "4px",
        "marginBottom": "15px",
        "border": "1px solid #495057"
    }),

    # Main content - 3 panels
    html.Div([
        # Left: Sector/Industry table
        html.Div([
            html.H3(id="left-panel-title", style={
                "textAlign": "center",
                "color": ThemeColors.TEXT_PRIMARY,
                "marginBottom": "10px",
                "fontSize": "14px"
            }),
            dash_table.DataTable(
                id="sector-table",
                columns=[],
                data=[],
                page_size=20,
                sort_action="native",
                style_table={
                    **TABLE_STYLE_TABLE,
                    "fontSize": "11px",
                    "maxHeight": "600px"
                },
                style_cell={
                    **TABLE_STYLE_CELL,
                    "fontSize": "11px",
                    "padding": "6px 8px",
                    "textAlign": "center",
                    "height": "32px",
                    "color": "#ffffff",
                    "backgroundColor": "transparent"
                },
                style_header={
                    **TABLE_STYLE_HEADER,
                    "fontSize": "10px",
                    "padding": "6px 8px",
                    "fontWeight": "bold",
                    "color": "#ffffff"
                },
                style_data_conditional=[
                    {
                        "if": {"state": "active"},
                        "border": "2px solid #8A2BE2",
                        "outline": "none"
                    },
                    # Sentiment coloring
                    {
                        "if": {"filter_query": '{sentiment} = "BULLISH"', "column_id": "sentiment"},
                        "backgroundColor": "#32a852",
                        "color": "#ffffff",
                        "fontWeight": "bold"
                    },
                    {
                        "if": {"filter_query": '{sentiment} = "SLIGHTLY BULLISH"', "column_id": "sentiment"},
                        "backgroundColor": "#5cb85c",
                        "color": "#ffffff",
                        "fontWeight": "bold"
                    },
                    {
                        "if": {"filter_query": '{sentiment} = "NEUTRAL"', "column_id": "sentiment"},
                        "backgroundColor": "#6c757d",
                        "color": "#ffffff",
                        "fontWeight": "bold"
                    },
                    {
                        "if": {"filter_query": '{sentiment} = "SLIGHTLY BEARISH"', "column_id": "sentiment"},
                        "backgroundColor": "#e67e7e",
                        "color": "#ffffff",
                        "fontWeight": "bold"
                    },
                    {
                        "if": {"filter_query": '{sentiment} = "BEARISH"', "column_id": "sentiment"},
                        "backgroundColor": "#de3557",
                        "color": "#ffffff",
                        "fontWeight": "bold"
                    }
                ]
            )
        ], className="panel", style={"flex": "1", "paddingRight": "10px"}),

        # Middle: Ticker breakdown table
        html.Div([
            html.H3(id="middle-panel-title", style={
                "textAlign": "center",
                "color": ThemeColors.TEXT_PRIMARY,
                "marginBottom": "10px",
                "fontSize": "14px"
            }),
            dash_table.DataTable(
                id="ticker-table",
                columns=[],
                data=[],
                page_size=25,
                sort_action="native",
                style_table={
                    **TABLE_STYLE_TABLE,
                    "fontSize": "11px",
                    "maxHeight": "600px"
                },
                style_cell={
                    **TABLE_STYLE_CELL,
                    "fontSize": "11px",
                    "padding": "4px 6px",
                    "textAlign": "center",
                    "height": "28px",
                    "color": "#ffffff",
                    "backgroundColor": "transparent"
                },
                style_header={
                    **TABLE_STYLE_HEADER,
                    "fontSize": "10px",
                    "padding": "4px 6px",
                    "fontWeight": "bold",
                    "color": "#ffffff"
                },
                style_data_conditional=[
                    {
                        "if": {"state": "active"},
                        "border": "2px solid #8A2BE2",
                        "outline": "none"
                    },
                    # Structure coloring
                    {
                        "if": {"filter_query": '{structure} = "BULLISH"', "column_id": "structure"},
                        "backgroundColor": "#32a852",
                        "color": "#ffffff",
                        "fontWeight": "bold"
                    },
                    {
                        "if": {"filter_query": '{structure} = "BEARISH"', "column_id": "structure"},
                        "backgroundColor": "#de3557",
                        "color": "#ffffff",
                        "fontWeight": "bold"
                    }
                ]
            )
        ], className="panel", style={"flex": "1", "padding": "0 10px"}),

        # Right: Option chain preview
        html.Div([
            html.H3("Option Chain Preview", style={
                "textAlign": "center",
                "color": ThemeColors.TEXT_PRIMARY,
                "marginBottom": "10px",
                "fontSize": "14px"
            }),
            dcc.Graph(
                id="chain-preview",
                figure=placeholder_fig("Select a ticker to preview"),
                config={"displayModeBar": False},
                style={"height": "600px"}
            )
        ], className="panel", style={"flex": "1", "paddingLeft": "10px"})
    ], style={
        "display": "flex",
        "flexDirection": "row",
        "alignItems": "flex-start"
    })

], style={"padding": "15px"})


# Callbacks
@dash.callback(
    [Output("sector-table", "columns"),
     Output("sector-table", "data"),
     Output("left-panel-title", "children")],
    [Input("view-toggle", "value"),
     Input("sector-month-dropdown", "value")]
)
def update_sector_table(view_type: str, selected_month: str):
    """Update sector/industry table."""

    # Load data
    top_plays_df = load_top_plays_by_sector(selected_month)
    unusual_df = load_unusual_volume_by_sector(selected_month)

    if top_plays_df.empty:
        empty_cols = [{"name": "No Data", "id": "empty"}]
        empty_data = [{"empty": "No data available for selected period"}]
        return empty_cols, empty_data, "No Data"

    # Calculate sentiment
    df = calculate_sector_sentiment(top_plays_df, unusual_df, level=view_type.rstrip('s'))

    # Define columns based on view
    if view_type == "sectors":
        title = "Sectors (click to view tickers)"
        columns = [
            {"name": "Sector", "id": "sector"},
            {"name": "Sentiment", "id": "sentiment"},
            {"name": "Combined %", "id": "combined_bullish_pct"},
            {"name": "Tickers", "id": "total_tickers"},
            {"name": "Bull", "id": "bullish_tickers"},
            {"name": "Bear", "id": "bearish_tickers"},
            {"name": "Score", "id": "avg_score"},
            {"name": "Flow ($)", "id": "total_flow", "type": "numeric", "format": {"specifier": "$,.0f"}}
        ]
    else:  # industries
        title = "Industries (click to view tickers)"
        columns = [
            {"name": "Sector", "id": "sector"},
            {"name": "Industry", "id": "industry"},
            {"name": "Sentiment", "id": "sentiment"},
            {"name": "Comb %", "id": "combined_bullish_pct"},
            {"name": "Tkrs", "id": "total_tickers"},
            {"name": "Bull", "id": "bullish_tickers"},
            {"name": "Score", "id": "avg_score"},
            {"name": "Flow ($)", "id": "total_flow", "type": "numeric", "format": {"specifier": "$,.0f"}}
        ]

    data = df.to_dict("records")

    return columns, data, title


@dash.callback(
    [Output("ticker-table", "columns"),
     Output("ticker-table", "data"),
     Output("middle-panel-title", "children")],
    [Input("sector-table", "active_cell"),
     Input("sector-table", "data"),
     Input("view-toggle", "value"),
     Input("sector-month-dropdown", "value")]
)
def update_ticker_table(active_cell, table_data, view_type, selected_month):
    """Update ticker table when sector/industry is clicked."""

    if not active_cell or not table_data:
        empty_cols = [{"name": "Select a row", "id": "empty"}]
        empty_data = [{"empty": "Click a sector/industry to see tickers"}]
        return empty_cols, empty_data, "Tickers"

    # Get selected row
    row_idx = active_cell.get("row", 0)
    if row_idx >= len(table_data):
        empty_cols = [{"name": "Invalid", "id": "empty"}]
        empty_data = [{"empty": "Invalid selection"}]
        return empty_cols, empty_data, "Tickers"

    row_data = table_data[row_idx]
    sector = row_data.get("sector")
    industry = row_data.get("industry") if view_type == "industries" else None

    # Load data
    top_plays_df = load_top_plays_by_sector(selected_month)
    unusual_df = load_unusual_volume_by_sector(selected_month)

    # Get tickers
    ticker_df = get_tickers_for_selection(top_plays_df, unusual_df, sector, industry)

    if ticker_df.empty:
        empty_cols = [{"name": "No tickers", "id": "empty"}]
        empty_data = [{"empty": "No tickers found"}]
        title = "No Tickers"
    else:
        # Build title
        if industry:
            title = f"Tickers in {industry} (click to view chain)"
        else:
            title = f"Tickers in {sector} (click to view chain)"

        # Define columns
        columns = [
            {"name": "Ticker", "id": "symbol"},
            {"name": "Type", "id": "structure"},
            {"name": "Score", "id": "final_score"},
            {"name": "C:P", "id": "pairedness"},
            {"name": "Unusual ($)", "id": "unusual_flow", "type": "numeric", "format": {"specifier": "$,.0f"}},
            {"name": "Flow Dir", "id": "unusual_direction"}
        ]

        data = ticker_df.to_dict("records")

        return columns, data, title

    return empty_cols, empty_data, title


@dash.callback(
    Output("chain-preview", "figure"),
    [Input("ticker-table", "active_cell"),
     Input("ticker-table", "data")],
    prevent_initial_call=True
)
def update_chain_preview(active_cell, ticker_data):
    """Update option chain preview when ticker is clicked."""

    if not active_cell or not ticker_data:
        return placeholder_fig("Select a ticker to preview")

    # Get selected ticker
    row_idx = active_cell.get("row", 0)
    if row_idx >= len(ticker_data):
        return placeholder_fig("Invalid selection")

    row_data = ticker_data[row_idx]
    symbol = row_data.get("symbol")
    expiration_date = row_data.get("expiration_date")
    structure = row_data.get("structure", "").strip().upper()

    if not symbol:
        return placeholder_fig("No ticker selected")

    try:
        # Build option chain figure
        fig = make_option_chain_figure(
            symbol=symbol,
            show_unusual=True,
            highlight_expiry=expiration_date,
            highlight_structure=structure
        )

        # Force fresh autoscale
        fig.update_layout(uirevision=None, autosize=True)
        fig.update_xaxes(autorange=True)
        fig.update_yaxes(autorange=True)
        fig.update_layout(yaxis2=dict(autorange=True))

        return fig
    except Exception as e:
        logger.error(f"Failed to generate chain preview for {symbol}: {e}")
        return placeholder_fig(f"Error loading {symbol}")