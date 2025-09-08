import sqlite3
import pandas as pd
import dash
from dash import html, dcc, dash_table, Input, Output, State
import plotly.graph_objects as go
import plotly.express as px
import numpy as np

from option_project_x.themes.app_theme import (
    TABLE_STYLE_CELL,
    TABLE_STYLE_HEADER,
    TABLE_STYLE_DATA_CONDITIONAL,
    TABLE_STYLE_TABLE,
    placeholder_fig,
    ThemeColors
)

# register this page with Dash
dash.register_page(__name__, path="/sector-analysis", name="Sector Analysis")

# path to our SQLite database
SQLITE_DB_PATH = "options.db"


def format_month_display(yyyy_mm):
    """Convert YYYY-MM format to readable month name format."""
    try:
        year, month = yyyy_mm.split('-')
        month_names = {
            '01': 'Jan', '02': 'Feb', '03': 'Mar', '04': 'Apr',
            '05': 'May', '06': 'Jun', '07': 'Jul', '08': 'Aug',
            '09': 'Sep', '10': 'Oct', '11': 'Nov', '12': 'Dec'
        }
        return f"{month_names.get(month, month)} {year}"
    except:
        return yyyy_mm


def get_market_structure_data(selected_month=None):
    """Load market structure data with optional month filtering."""
    conn = sqlite3.connect(SQLITE_DB_PATH)

    query = """
    SELECT
      ticker AS symbol,
      expiration_date,
      sector,
      industry,
      structure,
      pct_diff,
      avg_oi,
      days_to_expiry,
      pairedness,
      final_score
    FROM market_structure_report
    WHERE sector IS NOT NULL AND industry IS NOT NULL
    """

    params = []
    if selected_month:
        query += " AND substr(expiration_date, 1, 7) = ?"
        params.append(selected_month)

    query += " ORDER BY final_score DESC"

    df = pd.read_sql_query(query, conn, params=params, parse_dates=["expiration_date"])
    conn.close()

    if df.empty:
        return df

    # Format dates and normalize structure
    df["expiration_date"] = df["expiration_date"].dt.strftime("%Y-%m-%d")
    df["structure"] = df["structure"].astype(str).str.strip().str.upper()

    return df


def get_unusual_volume_data(selected_month=None):
    """Load unusual volume data with directional flow analysis."""
    conn = sqlite3.connect(SQLITE_DB_PATH)

    # Use the same query structure as unusual.py to ensure compatibility
    query = """
    SELECT
      ticker,
      expiration_date,
      side,
      COUNT(*) as event_count,
      SUM(CAST(total_spent AS REAL)) as total_spent,
      AVG(CAST(volume AS REAL)) as avg_volume
    FROM unusual_volume_report
    WHERE total_spent IS NOT NULL AND total_spent > 0
    """

    params = []
    if selected_month:
        query += " AND substr(expiration_date, 1, 7) = ?"
        params.append(selected_month)

    query += " GROUP BY ticker, expiration_date, side ORDER BY ticker, expiration_date"

    print(f"DEBUG: Query: {query}")
    print(f"DEBUG: Params: {params}")

    unusual_raw = pd.read_sql_query(query, conn, params=params)
    conn.close()

    print(f"DEBUG: Raw data shape: {unusual_raw.shape}")
    if len(unusual_raw) > 0:
        print(f"DEBUG: Sample data:")
        print(unusual_raw.head())
        print(f"DEBUG: Unique sides: {unusual_raw['side'].unique()}")
        print(
            f"DEBUG: Total spent stats: min={unusual_raw['total_spent'].min()}, max={unusual_raw['total_spent'].max()}, sum={unusual_raw['total_spent'].sum()}")

    if unusual_raw.empty:
        print("DEBUG: No unusual volume data found!")
        return pd.DataFrame()

    # Create a more explicit pivot
    pivot_data = []

    for (ticker, exp_date), group in unusual_raw.groupby(['ticker', 'expiration_date']):
        row_data = {
            'ticker': ticker,
            'expiration_date': exp_date,
            'CALL_event_count': 0,
            'PUT_event_count': 0,
            'CALL_total_spent': 0.0,
            'PUT_total_spent': 0.0
        }

        for _, row in group.iterrows():
            side_upper = row['side'].upper()
            if side_upper == 'CALL':
                row_data['CALL_event_count'] = row['event_count']
                row_data['CALL_total_spent'] = float(row['total_spent'])
            elif side_upper == 'PUT':
                row_data['PUT_event_count'] = row['event_count']
                row_data['PUT_total_spent'] = float(row['total_spent'])

        pivot_data.append(row_data)

    unusual_pivot = pd.DataFrame(pivot_data)

    print(f"DEBUG: After manual pivot, shape: {unusual_pivot.shape}")
    if len(unusual_pivot) > 0:
        print(f"DEBUG: Sample pivoted data:")
        print(unusual_pivot.head())
        print(f"DEBUG: CALL spent sum: {unusual_pivot['CALL_total_spent'].sum()}")
        print(f"DEBUG: PUT spent sum: {unusual_pivot['PUT_total_spent'].sum()}")

    # Calculate directional metrics using the explicit column names
    call_flow = unusual_pivot['CALL_total_spent']
    put_flow = unusual_pivot['PUT_total_spent']

    unusual_pivot['bullish_flow'] = call_flow
    unusual_pivot['bearish_flow'] = put_flow
    unusual_pivot['total_flow'] = call_flow + put_flow
    unusual_pivot['net_flow'] = call_flow - put_flow

    # Calculate flow ratio (bullish/bearish) - FIXED VERSION
    unusual_pivot['flow_ratio'] = np.where(
        put_flow > 0,
        call_flow / np.maximum(put_flow, 1e-10),  # Prevent division by zero
        np.where(call_flow > 0, 999, 1)  # Very bullish or neutral
    )

    # Total unusual events
    call_events = unusual_pivot['CALL_event_count']
    put_events = unusual_pivot['PUT_event_count']
    unusual_pivot['total_events'] = call_events + put_events

    print(f"DEBUG: Final metrics - Total flow sum: {unusual_pivot['total_flow'].sum()}")
    print(f"DEBUG: Final metrics - Total events sum: {unusual_pivot['total_events'].sum()}")

    # Format expiration date
    unusual_pivot["expiration_date"] = pd.to_datetime(unusual_pivot["expiration_date"]).dt.strftime("%Y-%m-%d")

    return unusual_pivot


def calculate_sector_industry_aggregations(market_df, unusual_df):
    """Calculate sector and industry level aggregations."""

    # Merge market structure with unusual volume
    if not unusual_df.empty:
        merged_df = market_df.merge(
            unusual_df,
            left_on=["symbol", "expiration_date"],
            right_on=["ticker", "expiration_date"],
            how="left"
        )
    else:
        merged_df = market_df.copy()
        # Add empty unusual volume columns
        unusual_cols = ['bullish_flow', 'bearish_flow', 'total_flow', 'net_flow',
                        'flow_ratio', 'total_events']
        for col in unusual_cols:
            merged_df[col] = 0

    # Fill NaN values
    fill_cols = ['bullish_flow', 'bearish_flow', 'total_flow', 'net_flow',
                 'flow_ratio', 'total_events']
    for col in fill_cols:
        if col in merged_df.columns:
            merged_df[col] = merged_df[col].fillna(0)

    # Industry-level aggregations
    industry_agg = merged_df.groupby(['sector', 'industry']).agg({
        'final_score': ['mean', 'count', 'std'],
        'pairedness': 'mean',
        'avg_oi': 'mean',
        'total_events': 'sum',
        'total_flow': 'sum',
        'bullish_flow': 'sum',
        'bearish_flow': 'sum',
        'net_flow': 'sum',
        'symbol': lambda x: ', '.join(sorted(set(x))[:5])
    }).round(3)

    # Flatten column names
    industry_agg.columns = [
        'avg_score', 'ticker_count', 'score_std', 'avg_pairedness', 'avg_oi',
        'total_unusual_events', 'total_money_flow', 'total_bullish_flow',
        'total_bearish_flow', 'total_net_flow', 'top_tickers'
    ]
    industry_agg = industry_agg.reset_index()

    # Calculate derived metrics
    industry_agg['consistency'] = np.where(
        industry_agg['score_std'].isna(),
        1.0,
        1 / (1 + industry_agg['score_std'])
    )

    industry_agg['unusual_intensity'] = np.where(
        industry_agg['ticker_count'] > 0,
        industry_agg['total_unusual_events'] / industry_agg['ticker_count'],
        0
    )

    industry_agg['industry_flow_ratio'] = np.where(
        industry_agg['total_bearish_flow'] > 0,
        industry_agg['total_bullish_flow'] / industry_agg['total_bearish_flow'],
        np.where(industry_agg['total_bullish_flow'] > 0, 999, 1)
    )

    # Classify flow direction
    industry_agg['flow_direction'] = np.select([
        industry_agg['industry_flow_ratio'] > 3.0,
        industry_agg['industry_flow_ratio'] > 1.5,
        industry_agg['industry_flow_ratio'] > 0.67,
        industry_agg['industry_flow_ratio'] > 0.33
    ], [
        'STRONGLY BULLISH',
        'BULLISH',
        'NEUTRAL',
        'BEARISH'
    ], default='STRONGLY BEARISH')

    # Calculate weighted score with bonuses
    unusual_bonus = 1 + (industry_agg['unusual_intensity'] * 0.1)  # Up to 10% bonus
    directional_bonus = np.where(
        industry_agg['flow_direction'].isin(['STRONGLY BULLISH', 'STRONGLY BEARISH']),
        1.05,  # 5% bonus for strong conviction
        1.0
    )

    industry_agg['weighted_score'] = (
            industry_agg['avg_score'] *
            industry_agg['consistency'] *
            np.log1p(industry_agg['ticker_count']) *
            unusual_bonus *
            directional_bonus
    ).round(3)

    # Rank industries
    industry_agg['industry_rank'] = industry_agg['weighted_score'].rank(
        ascending=False, method='dense'
    ).astype(int)
    industry_agg['rank_display'] = (
            industry_agg['industry_rank'].astype(str) +
            f'/{len(industry_agg)}'
    )

    # Sector-level aggregations
    sector_agg = industry_agg.groupby('sector').agg({
        'avg_score': 'mean',
        'ticker_count': 'sum',
        'weighted_score': 'mean',
        'avg_pairedness': 'mean',
        'total_unusual_events': 'sum',
        'total_money_flow': 'sum',
        'total_bullish_flow': 'sum',
        'total_bearish_flow': 'sum',
        'unusual_intensity': 'mean'
    }).round(3)

    sector_agg['industry_count'] = industry_agg.groupby('sector').size()
    sector_agg = sector_agg.reset_index()

    # Sector weighted score
    sector_agg['sector_weighted_score'] = (
            sector_agg['weighted_score'] *
            np.log1p(sector_agg['industry_count']) *
            np.log1p(sector_agg['ticker_count'])
    ).round(3)

    # Rank sectors
    sector_agg['sector_rank'] = sector_agg['sector_weighted_score'].rank(
        ascending=False, method='dense'
    ).astype(int)
    sector_agg['rank_display'] = (
            sector_agg['sector_rank'].astype(str) +
            f'/{len(sector_agg)}'
    )

    return (
        sector_agg.sort_values('sector_rank'),
        industry_agg.sort_values('industry_rank')
    )


def generate_smart_money_alerts(industry_df, sector_df, market_df, unusual_df):
    """Generate smart money positioning alerts with ticker details."""
    alerts = []

    # Merge market structure with unusual volume to get ticker-level details
    if not unusual_df.empty:
        ticker_details = market_df.merge(
            unusual_df,
            left_on=["symbol", "expiration_date"],
            right_on=["ticker", "expiration_date"],
            how="left"
        )
    else:
        ticker_details = market_df.copy()
        # Add empty unusual volume columns
        unusual_cols = ['bullish_flow', 'bearish_flow', 'total_flow', 'net_flow',
                        'flow_ratio', 'total_events']
        for col in unusual_cols:
            ticker_details[col] = 0

    # Fill NaN values
    fill_cols = ['bullish_flow', 'bearish_flow', 'total_flow', 'net_flow',
                 'flow_ratio', 'total_events']
    for col in fill_cols:
        if col in ticker_details.columns:
            ticker_details[col] = ticker_details[col].fillna(0)

    # Industry alerts with ticker breakdowns
    for _, row in industry_df.iterrows():
        reasons = []
        level = "INFO"

        # Get tickers for this industry
        industry_tickers = ticker_details[
            (ticker_details['sector'] == row['sector']) &
            (ticker_details['industry'] == row['industry'])
            ].copy()

        if len(industry_tickers) == 0:
            continue

        # Sort by unusual activity and score
        industry_tickers['combined_score'] = (
                industry_tickers['final_score'] +
                industry_tickers['total_events'] * 0.1 +
                industry_tickers['total_flow'] / 10000
        )

        top_tickers = industry_tickers.nlargest(5, 'combined_score')

        # Create ticker details list
        ticker_details_list = []
        for _, ticker_row in top_tickers.iterrows():
            ticker_info = {
                'symbol': ticker_row['symbol'],
                'score': round(ticker_row['final_score'], 2),
                'events': int(ticker_row['total_events']),
                'flow': ticker_row['total_flow'],
                'direction': 'BULLISH' if ticker_row['bullish_flow'] > ticker_row['bearish_flow'] else 'BEARISH' if
                ticker_row['bearish_flow'] > 0 else 'NEUTRAL'
            }
            ticker_details_list.append(ticker_info)

        # High unusual activity with directional bias
        if (row['total_unusual_events'] > 10 and
                row['flow_direction'] in ['STRONGLY BULLISH', 'STRONGLY BEARISH']):
            reasons.append(f"{int(row['total_unusual_events'])} events, {row['flow_direction'].lower()}")
            level = "HIGH"

        # Large money flow
        if row['total_money_flow'] > 1000000:
            reasons.append(f"${row['total_money_flow']:,.0f} unusual flow")
            if level != "HIGH":
                level = "MEDIUM"

        # Top rank with activity
        if row['industry_rank'] <= 5 and row['total_unusual_events'] > 5:
            reasons.append(f"Top #{row['industry_rank']} with unusual activity")
            if level == "INFO":
                level = "MEDIUM"

        # High scoring tickers
        high_score_tickers = [t for t in ticker_details_list if t['score'] > 8.0]
        if len(high_score_tickers) >= 2:
            reasons.append(f"{len(high_score_tickers)} high-scoring tickers")
            if level == "INFO":
                level = "MEDIUM"

        if reasons:
            alerts.append({
                'type': 'INDUSTRY',
                'name': f"{row['sector']} - {row['industry']}",
                'level': level,
                'rank': row['industry_rank'],
                'reasons': ' | '.join(reasons),
                'flow_direction': row['flow_direction'],
                'money_flow': row['total_money_flow'],
                'ticker_details': ticker_details_list,
                'ticker_count': len(industry_tickers)
            })

    # Sort by priority
    level_priority = {'HIGH': 3, 'MEDIUM': 2, 'INFO': 1}
    alerts.sort(key=lambda x: (level_priority[x['level']], x['money_flow']), reverse=True)

    return alerts[:10]  # Top 10 alerts


def create_enhanced_alert_components(alerts):
    """Create enhanced alert components with ticker details."""
    alert_components = []

    for alert in alerts:
        if alert['level'] == 'HIGH':
            bg_color = "rgba(220, 53, 69, 0.2)"
            badge_color = "#dc3545"
            border_color = "#dc3545"
        elif alert['level'] == 'MEDIUM':
            bg_color = "rgba(255, 193, 7, 0.2)"
            badge_color = "#ffc107"
            border_color = "#ffc107"
        else:
            bg_color = "rgba(23, 162, 184, 0.2)"
            badge_color = "#17a2b8"
            border_color = "#17a2b8"

        # Create ticker breakdown
        ticker_components = []
        for ticker_info in alert['ticker_details']:

            # Color code by flow direction
            if ticker_info['direction'] == 'BULLISH':
                direction_color = "#28a745"
                direction_icon = "↑"
            elif ticker_info['direction'] == 'BEARISH':
                direction_color = "#dc3545"
                direction_icon = "↓"
            else:
                direction_color = "#6c757d"
                direction_icon = "→"

            ticker_component = html.Div([
                html.Span(ticker_info['symbol'], style={
                    "fontWeight": "bold",
                    "color": "white",
                    "marginRight": "6px",
                    "fontSize": "10px"
                }),
                html.Span(f"Score: {ticker_info['score']}", style={
                    "color": "#ffd700" if ticker_info['score'] > 8.0 else "lightgray",
                    "marginRight": "6px",
                    "fontSize": "9px"
                }),
                html.Span(f"{ticker_info['events']} events", style={
                    "color": "lightblue",
                    "marginRight": "6px",
                    "fontSize": "9px"
                }) if ticker_info['events'] > 0 else None,
                html.Span(f"${ticker_info['flow']:,.0f}", style={
                    "color": "lightgreen",
                    "marginRight": "4px",
                    "fontSize": "9px"
                }) if ticker_info['flow'] > 0 else None,
                html.Span(f"{direction_icon} {ticker_info['direction']}", style={
                    "color": direction_color,
                    "fontSize": "9px",
                    "fontWeight": "bold"
                })
            ], style={
                "display": "inline-block",
                "backgroundColor": "rgba(0,0,0,0.3)",
                "padding": "2px 6px",
                "borderRadius": "3px",
                "marginRight": "4px",
                "marginBottom": "2px",
                "border": f"1px solid {direction_color}"
            })
            ticker_components.append(ticker_component)

        alert_card = html.Div([
            # Header row
            html.Div([
                html.Span(alert['level'], style={
                    "backgroundColor": badge_color,
                    "color": "white",
                    "padding": "2px 6px",
                    "borderRadius": "3px",
                    "fontSize": "9px",
                    "fontWeight": "bold",
                    "marginRight": "8px"
                }),
                html.Span(alert['name'], style={
                    "fontWeight": "bold",
                    "fontSize": "11px",
                    "color": "white"
                }),
                html.Span(f" (#{alert['rank']})", style={
                    "color": "gray",
                    "fontSize": "10px"
                }),
                html.Div([
                    html.Span(f"${alert['money_flow']:,.0f}", style={
                        "color": "lightgreen",
                        "fontSize": "10px",
                        "fontWeight": "bold",
                        "marginRight": "8px"
                    }),
                    html.Span(alert['flow_direction'], style={
                        "color": "#28a745" if 'BULLISH' in alert['flow_direction'] else "#dc3545" if 'BEARISH' in alert[
                            'flow_direction'] else "gray",
                        "fontSize": "10px",
                        "fontWeight": "bold"
                    })
                ], style={
                    "float": "right"
                })
            ], style={
                "marginBottom": "4px",
                "overflow": "hidden"  # Clear float
            }),

            # Reasons row
            html.Div(alert['reasons'], style={
                "fontSize": "10px",
                "marginBottom": "6px",
                "color": "lightgray"
            }),

            # Ticker breakdown section
            html.Div([
                html.Div([
                    html.Span("Key Tickers:", style={
                        "fontSize": "9px",
                        "fontWeight": "bold",
                        "color": "white",
                        "marginBottom": "3px",
                        "display": "block"
                    }),
                    html.Div(ticker_components, style={
                        "display": "flex",
                        "flexWrap": "wrap",
                        "gap": "2px"
                    })
                ])
            ], style={
                "backgroundColor": "rgba(0,0,0,0.2)",
                "padding": "4px 6px",
                "borderRadius": "3px",
                "marginTop": "4px",
                "border": "1px solid rgba(255,255,255,0.1)"
            }) if ticker_components else None

        ], style={
            "backgroundColor": bg_color,
            "border": f"1px solid {border_color}",
            "borderRadius": "6px",
            "padding": "10px",
            "marginBottom": "8px",
            "position": "relative"
        })
        alert_components.append(alert_card)

    if not alert_components:
        alert_components = [html.P("No significant alerts", style={
            "textAlign": "center",
            "color": "gray",
            "fontStyle": "italic"
        })]

    return alert_components


def get_month_options():
    """Get available months for dropdown."""
    conn = sqlite3.connect(SQLITE_DB_PATH)
    df = pd.read_sql_query(
        "SELECT DISTINCT substr(expiration_date, 1, 7) as month FROM market_structure_report ORDER BY month",
        conn
    )
    conn.close()

    options = []
    for month in df['month'].dropna():
        readable_month = format_month_display(month)
        options.append({"label": readable_month, "value": month})

    return options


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
            "Aggregated C:P rankings by sector and industry with unusual volume flow analysis. Higher scores with directional flow indicate smart money positioning.",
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
                }
            )
        ], style={
            "display": "flex",
            "alignItems": "center",
            "marginRight": "20px"
        }),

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

    # Smart Money Alerts
    html.Div([
        html.H3("Smart Money Alerts", style={
            "textAlign": "center",
            "color": ThemeColors.TEXT_PRIMARY,
            "marginBottom": "10px",
            "fontSize": "16px"
        }),
        html.Div(id="smart-money-alerts")
    ], style={
        "backgroundColor": "rgba(25, 25, 25, 0.8)",
        "border": "1px solid #495057",
        "borderRadius": "8px",
        "padding": "15px",
        "marginBottom": "15px"
    }),

    # Main content
    html.Div([
        # Table
        html.Div([
            dash_table.DataTable(
                id="sector-table",
                columns=[],
                data=[],
                page_size=20,
                sort_action="native",
                style_table={
                    **TABLE_STYLE_TABLE,
                    "fontSize": "11px"
                },
                style_cell={
                    **TABLE_STYLE_CELL,
                    "fontSize": "11px",
                    "padding": "6px 8px",
                    "textAlign": "left",
                    "height": "32px"
                },
                style_header={
                    **TABLE_STYLE_HEADER,
                    "fontSize": "11px",
                    "padding": "6px 8px",
                    "fontWeight": "bold"
                },
                style_data_conditional=[
                    {
                        "if": {"state": "active"},
                        "border": "1px solid #8A2BE2",
                        "backgroundColor": "rgba(138, 43, 226, 0.1)",
                    },
                    {
                        "if": {"filter_query": "{sector_rank} <= 3"},
                        "backgroundColor": "rgba(40, 167, 69, 0.15)",
                    },
                    {
                        "if": {"filter_query": "{industry_rank} <= 5"},
                        "backgroundColor": "rgba(40, 167, 69, 0.15)",
                    },
                    {
                        "if": {"filter_query": "{total_money_flow} > 1000000"},
                        "backgroundColor": "rgba(255, 215, 0, 0.2)",
                        "fontWeight": "bold"
                    }
                ]
            )
        ], className="panel", style={"flex": "1", "paddingRight": "15px"}),

        # Chart
        html.Div([
            html.H3("Performance Analysis", style={
                "textAlign": "center",
                "color": ThemeColors.TEXT_PRIMARY,
                "marginBottom": "10px",
                "fontSize": "16px"
            }),
            dcc.Graph(
                id="sector-chart",
                figure=placeholder_fig("Select view to see analysis"),
                config={"displayModeBar": False}
            )
        ], className="panel", style={"flex": "1", "paddingLeft": "15px"})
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
     Output("smart-money-alerts", "children")],
    [Input("view-toggle", "value"),
     Input("sector-month-dropdown", "value")]
)
def update_page_content(view_type, selected_month):
    """Update table, data, and alerts based on selections."""

    # Load data
    market_df = get_market_structure_data(selected_month)
    unusual_df = get_unusual_volume_data(selected_month)

    if market_df.empty:
        empty_cols = [{"name": "No Data", "id": "empty"}]
        empty_data = [{"empty": "No data available"}]
        empty_alerts = [html.P("No data available", style={"textAlign": "center"})]
        return empty_cols, empty_data, empty_alerts

    # Calculate aggregations
    sector_df, industry_df = calculate_sector_industry_aggregations(market_df, unusual_df)

    # Generate enhanced alerts with ticker details
    alerts = generate_smart_money_alerts(industry_df, sector_df, market_df, unusual_df)
    alert_components = create_enhanced_alert_components(alerts)

    # Table columns and data
    if view_type == "sectors":
        columns = [
            {"name": "Rank", "id": "rank_display"},
            {"name": "Sector", "id": "sector"},
            {"name": "Industries", "id": "industry_count"},
            {"name": "Tickers", "id": "ticker_count"},
            {"name": "Avg Score", "id": "avg_score"},
            {"name": "Weighted Score", "id": "sector_weighted_score"},
            {"name": "Unusual Events", "id": "total_unusual_events"},
            {"name": "Money Flow ($)", "id": "total_money_flow", "type": "numeric", "format": {"specifier": "$,.0f"}},
        ]
        data = sector_df.to_dict("records")
    else:
        columns = [
            {"name": "Rank", "id": "rank_display"},
            {"name": "Sector", "id": "sector"},
            {"name": "Industry", "id": "industry"},
            {"name": "Tickers", "id": "ticker_count"},
            {"name": "Avg Score", "id": "avg_score"},
            {"name": "Weighted Score", "id": "weighted_score"},
            {"name": "Flow Direction", "id": "flow_direction"},
            {"name": "Money Flow ($)", "id": "total_money_flow", "type": "numeric", "format": {"specifier": "$,.0f"}},
            {"name": "Top Tickers", "id": "top_tickers"}
        ]
        data = industry_df.to_dict("records")

    return columns, data, alert_components


@dash.callback(
    Output("sector-chart", "figure"),
    [Input("view-toggle", "value"),
     Input("sector-month-dropdown", "value")]
)
def update_chart(view_type, selected_month):
    """Update chart visualization."""

    market_df = get_market_structure_data(selected_month)
    unusual_df = get_unusual_volume_data(selected_month)

    if market_df.empty:
        return placeholder_fig("No data available")

    sector_df, industry_df = calculate_sector_industry_aggregations(market_df, unusual_df)

    if view_type == "sectors":
        if sector_df.empty:
            return placeholder_fig("No sector data")

        fig = px.bar(
            sector_df.head(10),
            x="sector_weighted_score",
            y="sector",
            orientation="h",
            title="Top 10 Sectors by Weighted Score",
            color="total_money_flow",
            color_continuous_scale="Viridis"
        )
        fig.update_layout(
            height=400,
            yaxis_title="",
            xaxis_title="Weighted Score",
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
            font={"color": "white", "size": 10}
        )
    else:
        if industry_df.empty:
            return placeholder_fig("No industry data")

        fig = px.scatter(
            industry_df.head(20),
            x="avg_score",
            y="weighted_score",
            size="total_money_flow",
            color="flow_direction",
            hover_data=["industry", "sector"],
            title="Industry Performance vs Unusual Flow"
        )
        fig.update_layout(
            height=400,
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
            font={"color": "white", "size": 10}
        )

    return fig