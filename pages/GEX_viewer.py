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


def build_ticker_summary(
    df: pd.DataFrame,
    near_term_cutoff: int = 30,
    half_life_days: float = 21.0
) -> pd.DataFrame:
    """
    From per-expiry rows -> one row per ticker.
    Computes near-term (<=30D) weighted net GEX + all-exp net GEX + dominant expiry,
    and adds peer-normalized percentile within industry.
    """
    if df is None or df.empty:
        return pd.DataFrame()

    df = df.copy()
    df = enrich_with_sector_industry(df)

    # Ensure numeric types
    df["days_to_expiry"] = pd.to_numeric(df.get("days_to_expiry", 0), errors="coerce").fillna(0).astype(int)
    df["net_gex"] = pd.to_numeric(df.get("net_gex", 0.0), errors="coerce").fillna(0.0)

    # Weight nearer expirations more (exponential decay): weight = exp(-dte / half_life)
    df["dte_weight"] = np.exp(-df["days_to_expiry"].clip(lower=0) / float(half_life_days))

    near_df = df[df["days_to_expiry"] <= near_term_cutoff].copy()

    # Near-term weighted net gex (sum of weighted net_gex)
    if near_df.empty:
        near_agg = pd.DataFrame({"symbol": df["symbol"].unique()})
        near_agg["near30d_net_gex"] = 0.0
        near_agg["near30d_abs_net_gex"] = 0.0
        near_agg["near30d_rows"] = 0
    else:
        near_agg = (near_df.groupby("symbol", as_index=False)
                    .apply(lambda g: pd.Series({
                        "near30d_net_gex": float((g["net_gex"] * g["dte_weight"]).sum()),
                        "near30d_abs_net_gex": float((g["net_gex"] * g["dte_weight"]).abs().sum()),
                        "near30d_rows": int(len(g)),
                    }))
                    .reset_index(drop=True))

    # All-exp net gex
    all_agg = df.groupby("symbol", as_index=False).agg(
        all_net_gex=("net_gex", "sum"),
        all_abs_net_gex=("net_gex", lambda x: float(np.abs(x).sum())),
        rows=("net_gex", "size"),
        sector=("sector", "first"),
        industry=("industry", "first"),
        full_name=("full_name", "first"),
    )

    # Dominant expiry (largest abs(net_gex) per ticker)
    df["abs_net_gex"] = df["net_gex"].abs()
    dom_idx = df.groupby("symbol")["abs_net_gex"].idxmax()
    dom = df.loc[dom_idx, ["symbol", "expiration_date", "net_gex", "days_to_expiry"]].copy()
    dom = dom.rename(columns={
        "expiration_date": "dominant_expiry",
        "net_gex": "dominant_expiry_net_gex",
        "days_to_expiry": "dominant_expiry_dte",
    })

    # Merge
    out = all_agg.merge(near_agg, on="symbol", how="left").merge(dom, on="symbol", how="left")
    out["near30d_net_gex"] = out["near30d_net_gex"].fillna(0.0)
    out["near30d_abs_net_gex"] = out["near30d_abs_net_gex"].fillna(0.0)
    out["near30d_rows"] = out["near30d_rows"].fillna(0).astype(int)

    # Engine contribution: abs(dominant) / abs(all)
    out["engine_contribution"] = np.where(
        out["all_abs_net_gex"] > 0,
        (out["dominant_expiry_net_gex"].abs() / out["all_abs_net_gex"]),
        0.0
    )

    # Peer-normalized percentile within INDUSTRY based on near30d_abs_net_gex
    def _pct_rank(s: pd.Series) -> pd.Series:
        return s.rank(pct=True, method="average")

    out["peer_pct_industry_near30d"] = (
        out.groupby("industry")["near30d_abs_net_gex"].transform(_pct_rank).fillna(0.0)
    )

    # Display helpers
    out["near30d_net_gex_b"] = (out["near30d_net_gex"] / 1e9).round(2)
    out["all_net_gex_b"] = (out["all_net_gex"] / 1e9).round(2)
    out["engine_contribution_pct"] = (out["engine_contribution"] * 100).round(0).astype(int)
    out["peer_pct_industry_near30d"] = (out["peer_pct_industry_near30d"] * 100).round(0).astype(int)

    # Sort: biggest near-term engine first (then peer rank)
    out = out.sort_values(["near30d_abs_net_gex", "peer_pct_industry_near30d"], ascending=False)
    return out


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


# Ticker Summary panel (peer-normalized, near-term weighted)
html.Div([
    html.H3("Ticker Summary (≤30D Engine + Peer Context)", style={
        "textAlign": "center",
        "color": ThemeColors.TEXT_PRIMARY,
        "marginBottom": "10px",
        "fontSize": "15px"
    }),
    dash_table.DataTable(
        id="gex-ticker-summary-table",
        columns=[
            {"name": "Ticker", "id": "symbol"},
            {"name": "Sector", "id": "sector"},
            {"name": "Industry", "id": "industry"},
            {"name": "≤30D Net GEX ($B)", "id": "near30d_net_gex_b"},
            {"name": "Peer %", "id": "peer_pct_industry_near30d"},
            {"name": "Engine Exp", "id": "dominant_expiry"},
            {"name": "Engine DTE", "id": "dominant_expiry_dte"},
            {"name": "Engine %", "id": "engine_contribution_pct"},
            {"name": "All Net GEX ($B)", "id": "all_net_gex_b"},
        ],
        data=[],
        page_size=12,
        sort_action="native",
        style_table={
            **TABLE_STYLE_TABLE,
            "fontSize": "11px",
            "maxHeight": "330px",
            "overflowY": "auto",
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
        style_header={
            **TABLE_STYLE_HEADER,
            "fontSize": "10px",
            "padding": "4px 6px",
            "height": "25px",
            "fontWeight": "bold",
            "color": "#ffffff"
        },
        style_cell_conditional=[
            {"if": {"column_id": "symbol"}, "width": "60px", "maxWidth": "60px"},
            {"if": {"column_id": "sector"}, "width": "120px", "maxWidth": "160px", "textAlign": "left"},
            {"if": {"column_id": "industry"}, "width": "170px", "maxWidth": "240px", "textAlign": "left"},
            {"if": {"column_id": "peer_pct_industry_near30d"}, "width": "60px", "maxWidth": "60px"},
            {"if": {"column_id": "dominant_expiry"}, "width": "85px", "maxWidth": "85px", "fontSize": "10px"},
            {"if": {"column_id": "dominant_expiry_dte"}, "width": "70px", "maxWidth": "70px"},
            {"if": {"column_id": "engine_contribution_pct"}, "width": "70px", "maxWidth": "70px"},
        ],
        style_data_conditional=[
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
            # Peer percentile highlight
            {
                "if": {"filter_query": "{peer_pct_industry_near30d} >= 90", "column_id": "peer_pct_industry_near30d"},
                "backgroundColor": "rgba(39, 174, 96, 0.85)",
                "color": "#ffffff",
                "fontWeight": "bold",
            },
            {
                "if": {"filter_query": "{peer_pct_industry_near30d} >= 75 && {peer_pct_industry_near30d} < 90", "column_id": "peer_pct_industry_near30d"},
                "backgroundColor": "rgba(243, 156, 18, 0.85)",
                "color": "#ffffff",
                "fontWeight": "bold",
            },
        ],
    ),
], className="panel", style={"marginTop": "12px", "marginBottom": "12px"}),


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
                        html.Span("📍 PIN_RISK", style={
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
    Output("gex-ticker-summary-table", "data"),
    [Input("gex-search", "value"),
     Input("gex-month-dropdown", "value"),
     Input("gex-regime-dropdown", "value")]
)
def update_ticker_summary(search_value: str, selected_month: str, selected_regime: str) -> list:
    """Update the ticker summary panel based on the same filters as the main table."""
    df = load_gex_plays()
    df = filter_data(
        df,
        search_value or "",
        selected_month or "",
        selected_regime or "ALL",
        ""  # interpretation filter (reserved)
    )
    summary_df = build_ticker_summary(df, near_term_cutoff=30, half_life_days=21.0)
    if summary_df is None or summary_df.empty:
        return []
    return summary_df.to_dict("records")


@dash.callback(
    Output("gex-preview-graph", "figure"),
    [Input("gex-table", "active_cell"),
     Input("gex-table", "data")],
    [State("gex-table", "page_current"),
     State("gex-table", "page_size")],
    prevent_initial_call=True
)
def update_preview(active_cell: dict, rows: list, page_current: int, page_size: int):
    """Update preview graph when a row is clicked."""
    if not active_cell or not rows:
        return placeholder_fig("Select a ticker on the left")

    # Calculate absolute row index
    page_current = page_current or 0
    page_size = page_size or 25
    abs_idx = page_current * page_size + active_cell.get("row", 0)

    # Validate index
    if abs_idx < 0 or abs_idx >= len(rows):
        return placeholder_fig("Select a ticker on the left")

    # Extract row data
    row_data = rows[abs_idx]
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
