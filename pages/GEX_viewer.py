"""
GEX Plays page - displays ranked tickers based on GEX-enhanced analysis.
Shows whether large OI will accelerate or dampen price action.
"""

import logging
from pathlib import Path
import json
from functools import lru_cache
import numpy as np

import dash
import pandas as pd
import sqlite3
from dash import html, dcc, dash_table, Input, Output, State

from option_project_x.themes.app_theme import (
    TABLE_STYLE_CELL,
    TABLE_STYLE_HEADER,
    TABLE_STYLE_DATA_CONDITIONAL,
    TABLE_STYLE_TABLE,
    placeholder_fig,
    ThemeColors
)
from option_project_x.scripts.utils import make_option_chain_figure

# Configure logging
logger = logging.getLogger(__name__)


# ============================================================================
# TICKER METADATA (sector / industry enrichment via tickers.json)
# ============================================================================

@lru_cache(maxsize=1)
def _ticker_meta_map() -> dict:
    """Build a dict: SYMBOL -> {'sector': str, 'industry': str, 'full_name': str}."""
    here = Path(__file__).resolve()
    candidates = [
        here.parent / "tickers.json",
        here.parent.parent / "tickers.json",
        here.parent.parent.parent / "tickers.json",
    ]

    tickers_path = next((p for p in candidates if p.exists()), None)
    if not tickers_path:
        logger.warning("tickers.json not found; sector/industry enrichment disabled.")
        return {}

    try:
        raw = json.loads(tickers_path.read_text(encoding="utf-8"))
    except Exception as e:
        logger.warning(f"Failed to read tickers.json: {e}")
        return {}

    meta: dict = {}
    for sector, industries in (raw or {}).items():
        if not isinstance(industries, dict):
            continue
        for industry, items in industries.items():
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                sym = (item.get("symbol") or "").strip().upper()
                if not sym:
                    continue
                meta[sym] = {
                    "sector": sector,
                    "industry": industry,
                    "full_name": (item.get("full_name") or "").strip()
                }
    return meta


def enrich_with_sector_industry(df: pd.DataFrame) -> pd.DataFrame:
    """Add sector/industry/full_name columns based on tickers.json."""
    if df is None or df.empty or "symbol" not in df.columns:
        return df

    meta = _ticker_meta_map()
    syms = df["symbol"].astype(str).str.strip().str.upper()

    if not meta:
        df["sector"] = "UNKNOWN"
        df["industry"] = "UNKNOWN"
        df["full_name"] = ""
        return df

    df["sector"] = syms.map(lambda s: meta.get(s, {}).get("sector", "UNKNOWN"))
    df["industry"] = syms.map(lambda s: meta.get(s, {}).get("industry", "UNKNOWN"))
    df["full_name"] = syms.map(lambda s: meta.get(s, {}).get("full_name", ""))
    return df


# Register page
dash.register_page(__name__, path="/gex-plays", name="GEX Plays")

# Use Path for cross-platform compatibility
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


def load_gex_plays() -> pd.DataFrame:
    """
    Load GEX-ranked plays from database.

    Returns:
        DataFrame with GEX analysis, scores, and computed ranks.
    """
    if not SQLITE_DB_PATH.exists():
        logger.warning(f"Database not found at {SQLITE_DB_PATH}")
        return pd.DataFrame()

    try:
        with sqlite3.connect(str(SQLITE_DB_PATH)) as conn:
            df = pd.read_sql_query(
                """
                SELECT
                  ticker           AS symbol,
                  expiration_date,
                  structure,
                  gex_regime,
                  interpretation,
                  gex_adjusted_score,
                  net_gex,
                  avg_oi,
                  days_to_expiry,
                  pct_diff,
                  spot_price,
                  gex_multiplier,
                  base_score
                FROM gex_ranked_plays
                ORDER BY gex_adjusted_score DESC
                """,
                conn,
                parse_dates=["expiration_date"]
            )
    except Exception as e:
        logger.error(f"Failed to load GEX plays data: {e}")
        return pd.DataFrame()

    if df.empty:
        return df

    # Format dates
    df["expiration_date"] = df["expiration_date"].dt.strftime("%Y-%m-%d")

    # Normalize columns for consistent filtering
    df["structure"] = df["structure"].astype(str).str.strip().str.upper()
    df["gex_regime"] = df["gex_regime"].astype(str).str.strip().str.upper()
    df["interpretation"] = df["interpretation"].astype(str).str.strip().str.upper()

    # Format net_gex for display (in billions)
    df["net_gex_display"] = (df["net_gex"] / 1e9).round(2)

    # Add sector/industry metadata
    df = enrich_with_sector_industry(df)

    # Compute ranks
    total_n = len(df)
    if total_n > 0:
        ranks = df["gex_adjusted_score"].rank(ascending=False, method="dense").astype(int)
        df["rank_numeric"] = ranks
        df["final_rank"] = ranks.astype(str) + f"/{total_n}"
    else:
        df["rank_numeric"] = 0
        df["final_rank"] = ""

    # Sort by rank
    df = df.sort_values("rank_numeric")

    return df


def get_month_options(df: pd.DataFrame, search_term: str = "") -> list:
    """Generate dropdown options for month filtering with counts."""
    if df.empty:
        return []

    # Apply search filter if provided
    if search_term:
        term = search_term.strip().upper()
        df = df[df["symbol"].str.upper().str.contains(term, na=False)]

    # Extract YYYY-MM from expiration dates
    df["expiry_month"] = df["expiration_date"].str[:7]
    months = sorted(df["expiry_month"].dropna().unique())

    # Build options with readable names and counts
    options = []
    for month in months:
        count = len(df[df['expiry_month'] == month])
        readable_month = format_month_display(month)
        options.append({
            "label": f"{readable_month} ({count})",
            "value": month
        })

    return options


def filter_data(
        df: pd.DataFrame,
        search_term: str = "",
        selected_month: str = "",
        selected_regime: str = "",
        selected_interpretation: str = ""
) -> pd.DataFrame:
    """Apply filters to DataFrame."""
    if df.empty:
        return df

    # Search filter
    if search_term:
        term = search_term.strip().upper()
        df = df[df["symbol"].str.upper().str.contains(term, na=False)]

    # Month filter
    if selected_month:
        df["expiry_month"] = df["expiration_date"].str[:7]
        df = df[df["expiry_month"] == selected_month]
        df = df.drop(columns=["expiry_month"], errors="ignore")

    # Regime filter
    if selected_regime and selected_regime != "ALL":
        df = df[df["gex_regime"] == selected_regime]

    # Interpretation filter
    if selected_interpretation and selected_interpretation != "ALL":
        df = df[df["interpretation"] == selected_interpretation]

    # Always sort by rank
    return df.sort_values("rank_numeric")


layout = html.Div([
    # Info banner
    html.P(
        "GEX-Enhanced Plays: Discover whether large OI will accelerate or dampen price action",
        style={
            "fontSize": "11px",
            "fontStyle": "italic",
            "marginBottom": "10px",
            "color": ThemeColors.TEXT_PRIMARY,
            "textAlign": "center",
            "padding": "6px 10px",
            "backgroundColor": "rgba(138, 43, 226, 0.1)",
            "borderRadius": "4px",
            "border": "1px solid rgba(138, 43, 226, 0.2)"
        }
    ),

    html.Div([
        # Left panel: filters + table
        html.Div([
            # Filter controls
            html.Div([
                # Month filter
                html.Div([
                    html.Span("Month:", style={
                        "fontSize": "11px",
                        "fontWeight": "bold",
                        "color": "white",
                        "marginRight": "6px",
                        "lineHeight": "28px"
                    }),
                    dcc.Dropdown(
                        id="gex-month-dropdown",
                        options=[],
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
                    "marginRight": "15px"
                }),

                # Regime filter
                html.Div([
                    html.Span("Regime:", style={
                        "fontSize": "11px",
                        "fontWeight": "bold",
                        "color": "white",
                        "marginRight": "6px",
                        "lineHeight": "28px"
                    }),
                    dcc.Dropdown(
                        id="gex-regime-dropdown",
                        options=[
                            {"label": "All", "value": "ALL"},
                            {"label": "Negative γ", "value": "NEGATIVE_GAMMA"},
                            {"label": "Positive γ", "value": "POSITIVE_GAMMA"},
                            {"label": "Neutral", "value": "NEUTRAL"},
                        ],
                        value="ALL",
                        clearable=False,
                        style={
                            "width": "120px",
                            "fontSize": "11px",
                            "minHeight": "28px"
                        },
                        className="compact-dropdown"
                    )
                ], style={
                    "display": "flex",
                    "alignItems": "center",
                    "marginRight": "15px"
                }),

                # Search input
                html.Div([
                    html.Span("Search:", style={
                        "fontSize": "11px",
                        "fontWeight": "bold",
                        "color": "white",
                        "marginRight": "6px",
                        "lineHeight": "28px"
                    }),
                    dcc.Input(
                        id="gex-search",
                        type="text",
                        value="",
                        placeholder="Ticker...",
                        debounce=True,
                        style={
                            "width": "120px",
                            "padding": "4px 8px",
                            "borderRadius": "4px",
                            "border": "1px solid #495057",
                            "backgroundColor": "#495057",
                            "color": "white",
                            "fontSize": "11px",
                            "height": "28px"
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
                "marginBottom": "10px",
                "border": "1px solid #495057"
            }),

            # Data table
            dash_table.DataTable(
                id="gex-table",
                columns=[
                    {"name": "Ticker", "id": "symbol"},
                    {"name": "Expiry", "id": "expiration_date"},
                    {"name": "Type", "id": "structure"},
                    {"name": "GEX Regime", "id": "gex_regime"},
                    {"name": "Signal", "id": "interpretation"},
                    {"name": "Net GEX ($B)", "id": "net_gex_display"},
                    {"name": "DTE", "id": "days_to_expiry"},
                    {"name": "Score", "id": "gex_adjusted_score"},
                    {"name": "Rank", "id": "final_rank"},
                ],
                data=[],
                page_size=25,
                sort_action="native",
                hidden_columns=["gex_adjusted_score", "rank_numeric"],
                style_table={
                    **TABLE_STYLE_TABLE,
                    "fontSize": "11px"
                },
                style_cell={
                    **TABLE_STYLE_CELL,
                    "fontSize": "11px",
                    "padding": "4px 6px",
                    "textAlign": "center",
                    "height": "28px",
                    "lineHeight": "1.2",
                    "color": "#ffffff",
                    "backgroundColor": "transparent"
                },
                style_cell_conditional=[
                    {"if": {"column_id": "symbol"}, "width": "60px", "maxWidth": "60px"},
                    {"if": {"column_id": "expiration_date"}, "width": "85px", "maxWidth": "85px", "fontSize": "10px"},
                    {"if": {"column_id": "structure"}, "width": "60px", "maxWidth": "60px"},
                    {"if": {"column_id": "gex_regime"}, "width": "90px", "maxWidth": "90px", "fontSize": "10px"},
                    {"if": {"column_id": "interpretation"}, "width": "120px", "maxWidth": "120px", "fontSize": "9px"},
                    {"if": {"column_id": "net_gex_display"}, "width": "80px", "maxWidth": "80px"},
                    {"if": {"column_id": "days_to_expiry"}, "width": "45px", "maxWidth": "45px"},
                    {"if": {"column_id": "final_rank"}, "width": "50px", "maxWidth": "50px", "fontSize": "10px"},
                ],
                style_header={
                    **TABLE_STYLE_HEADER,
                    "fontSize": "10px",
                    "padding": "4px 6px",
                    "height": "25px",
                    "fontWeight": "bold",
                    "color": "#ffffff"
                },
                style_data_conditional=[
                    # Active/selected states
                    {
                        "if": {"state": "active"},
                        "border": "1px solid #8A2BE2",
                        "outline": "none",
                        "backgroundColor": "transparent",
                    },
                    {
                        "if": {"state": "selected"},
                        "border": "1px solid #8A2BE2",
                        "outline": "none",
                        "backgroundColor": "transparent",
                    },
                    # Structure colors (BULLISH/BEARISH)
                    {
                        "if": {"column_id": "structure"},
                        "backgroundColor": "transparent",
                        "color": "#ffffff"
                    },
                    {
                        "if": {"filter_query": '{structure} = "BULLISH"', "column_id": "structure"},
                        "backgroundColor": "#32a852",
                        "color": "#ffffff",
                        "fontWeight": "bold",
                    },
                    {
                        "if": {"filter_query": '{structure} = "BEARISH"', "column_id": "structure"},
                        "backgroundColor": "#de3557",
                        "color": "#ffffff",
                        "fontWeight": "bold",
                    },
                    # GEX Regime colors
                    {
                        "if": {"column_id": "gex_regime"},
                        "backgroundColor": "transparent",
                        "color": "#ffffff"
                    },
                    {
                        "if": {"filter_query": '{gex_regime} = "NEGATIVE_GAMMA"', "column_id": "gex_regime"},
                        "backgroundColor": "#ff6b6b",
                        "color": "#ffffff",
                        "fontWeight": "bold",
                    },
                    {
                        "if": {"filter_query": '{gex_regime} = "POSITIVE_GAMMA"', "column_id": "gex_regime"},
                        "backgroundColor": "#4ecdc4",
                        "color": "#ffffff",
                        "fontWeight": "bold",
                    },
                    {
                        "if": {"filter_query": '{gex_regime} = "NEUTRAL"', "column_id": "gex_regime"},
                        "backgroundColor": "#95a5a6",
                        "color": "#ffffff",
                    },
                    # Interpretation colors (Signal column)
                    {
                        "if": {"column_id": "interpretation"},
                        "backgroundColor": "transparent",
                        "color": "#ffffff",
                        "fontSize": "9px"
                    },
                    {
                        "if": {"filter_query": '{interpretation} = "ACCELERATOR_BULLISH"',
                               "column_id": "interpretation"},
                        "backgroundColor": "#27ae60",
                        "color": "#ffffff",
                        "fontWeight": "bold",
                    },
                    {
                        "if": {"filter_query": '{interpretation} = "ACCELERATOR_BEARISH"',
                               "column_id": "interpretation"},
                        "backgroundColor": "#e74c3c",
                        "color": "#ffffff",
                        "fontWeight": "bold",
                    },
                    {
                        "if": {"filter_query": '{interpretation} = "PIN_RISK"', "column_id": "interpretation"},
                        "backgroundColor": "#f39c12",
                        "color": "#ffffff",
                        "fontWeight": "bold",
                    },
                    {
                        "if": {"filter_query": '{interpretation} = "DAMPENER"', "column_id": "interpretation"},
                        "backgroundColor": "#3498db",
                        "color": "#ffffff",
                    },
                ]
            )
        ],
            className="panel",
            style={"flex": "1", "paddingRight": "15px"}),

        # Right panel: preview + legend
        html.Div([
            html.H3("Preview", style={
                "textAlign": "center",
                "color": ThemeColors.TEXT_PRIMARY,
                "marginBottom": "10px",
                "fontSize": "16px"
            }),
            dcc.Graph(
                id="gex-preview-graph",
                figure=placeholder_fig("Select a ticker on the left"),
                config={"displayModeBar": False}
            ),

            # GEX Signal Legend
            html.Div([
                html.H4("GEX Signal Guide", style={
                    "fontSize": "12px",
                    "fontWeight": "bold",
                    "marginTop": "15px",
                    "marginBottom": "8px",
                    "color": "#ffffff"
                }),
                html.Div([
                    html.Div([
                        html.Span("🚀 ACCELERATOR_BULLISH", style={
                            "fontSize": "10px",
                            "backgroundColor": "#27ae60",
                            "padding": "2px 6px",
                            "borderRadius": "3px",
                            "color": "white",
                            "fontWeight": "bold"
                        }),
                        html.P("Negative gamma + bullish OI = breakout fuel", style={
                            "fontSize": "9px",
                            "margin": "2px 0 6px 0",
                            "color": "#bbb"
                        })
                    ]),
                    html.Div([
                        html.Span("📉 ACCELERATOR_BEARISH", style={
                            "fontSize": "10px",
                            "backgroundColor": "#e74c3c",
                            "padding": "2px 6px",
                            "borderRadius": "3px",
                            "color": "white",
                            "fontWeight": "bold"
                        }),
                        html.P("Negative gamma + bearish OI = breakdown risk", style={
                            "fontSize": "9px",
                            "margin": "2px 0 6px 0",
                            "color": "#bbb"
                        })
                    ]),
                    html.Div([
                        html.Span("📌 PIN_RISK", style={
                            "fontSize": "10px",
                            "backgroundColor": "#f39c12",
                            "padding": "2px 6px",
                            "borderRadius": "3px",
                            "color": "white",
                            "fontWeight": "bold"
                        }),
                        html.P("Positive gamma near spot = price likely pinned", style={
                            "fontSize": "9px",
                            "margin": "2px 0 6px 0",
                            "color": "#bbb"
                        })
                    ]),
                    html.Div([
                        html.Span("🔄 DAMPENER", style={
                            "fontSize": "10px",
                            "backgroundColor": "#3498db",
                            "padding": "2px 6px",
                            "borderRadius": "3px",
                            "color": "white",
                            "fontWeight": "bold"
                        }),
                        html.P("Positive gamma regime = mean reversion likely", style={
                            "fontSize": "9px",
                            "margin": "2px 0 0 0",
                            "color": "#bbb"
                        })
                    ]),
                ], style={
                    "padding": "8px",
                    "backgroundColor": "rgba(255, 255, 255, 0.05)",
                    "borderRadius": "4px"
                })
            ], style={
                "marginTop": "15px",
                "padding": "10px",
                "backgroundColor": "#2c3e50",
                "borderRadius": "6px"
            })
        ],
            className="panel",
            style={"flex": "1", "paddingLeft": "15px"})
    ],
        style={
            "display": "flex",
            "flexDirection": "row",
            "alignItems": "flex-start",
            "marginTop": "15px"
        }),

], style={"padding": "15px"})


@dash.callback(
    Output("gex-month-dropdown", "options"),
    Input("gex-search", "value")
)
def populate_month_dropdown(search_value: str) -> list:
    """Populate month dropdown with available months and counts."""
    df = load_gex_plays()
    return get_month_options(df, search_value or "")


@dash.callback(
    Output("gex-table", "data"),
    [Input("gex-search", "value"),
     Input("gex-month-dropdown", "value"),
     Input("gex-regime-dropdown", "value")]
)
def update_gex_data(search_value: str, selected_month: str, selected_regime: str) -> list:
    """Update table data based on filters."""
    df = load_gex_plays()
    df = filter_data(
        df,
        search_value or "",
        selected_month or "",
        selected_regime or "ALL",
        ""  # interpretation filter (could add later)
    )
    return df.to_dict("records")


@dash.callback(
    Output("gex-preview-graph", "figure"),
    [Input("gex-table", "active_cell"),
     Input("gex-table", "derived_virtual_data")],
    prevent_initial_call=True
)
def update_preview(active_cell: dict, derived_data: list):
    """
    Update preview graph when a row is clicked.
    Uses derived_virtual_data to handle sorting correctly.
    """
    if not active_cell or not derived_data:
        return placeholder_fig("Select a ticker on the left")

    # Get the row index from the SORTED/FILTERED view
    row_idx = active_cell.get("row", 0)

    # Validate index
    if row_idx < 0 or row_idx >= len(derived_data):
        return placeholder_fig("Select a ticker on the left")

    # Extract row data from derived (sorted) data
    row_data = derived_data[row_idx]
    symbol = row_data.get("symbol")
    expiration_date = row_data.get("expiration_date")
    highlight_structure = (row_data.get("structure") or "").strip().upper()

    if not symbol:
        return placeholder_fig("Select a ticker on the left")

    try:
        # Build figure with structure-aware highlighting
        fig = make_option_chain_figure(
            symbol=symbol,
            show_unusual=True,
            highlight_expiry=expiration_date,
            highlight_structure=highlight_structure
        )

        # Force fresh autoscale
        fig.update_layout(uirevision=None, autosize=True)
        fig.update_xaxes(autorange=True)
        fig.update_yaxes(autorange=True)
        fig.update_layout(yaxis2=dict(autorange=True))

        return fig
    except Exception as e:
        logger.error(f"Failed to generate preview for {symbol}: {e}")
        return placeholder_fig(f"Error loading {symbol}")