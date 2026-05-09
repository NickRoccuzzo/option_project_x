# File: option_project_x/themes/app_theme.py
from dataclasses import dataclass
import plotly.graph_objects as go
from typing import Any, Dict, List, Optional


# ─── COLOR PALETTE ─────────────────────────────────────────
@dataclass(frozen=True)
class ThemeColors:

    FONT_FAMILY = "'Inter', 'Segoe UI', 'Roboto', 'Arial', sans-serif"
    ACCENT = "#223538"
    TEXT_PRIMARY: str = "#e8ebe8"
    TEXT_ON_DARK: str = "#ffffff"

    # PLOTLY GRAPH COLORS
    BACKGROUND_COLOR: str = "#020302"
    PAPER_BACKGROUND_COLOR: str = "#020302"

    # X-AXIS Expiry Dates Font Size
    EXPIRATION_DATES_FONT_SIZE: int = 13

    # Y-AXIS2 OPEN-INTEREST Fonts & Size (OI)
    TITLE_FONT_FAMILY: str = "'Inter', 'Segoe UI', 'Roboto', 'Arial', sans-serif"
    TITLE_FONT_SIZE: int = 22

    # OPEN-INTEREST Bar Graphs (OI)
    BAR_CALL_COLOR: str = "#6ad499"
    BAR_PUT_COLOR: str = "#fca977"

    # MAX_CALL // MAX_PUT OI-squares
    # SHAPE
    MARKER_CALL_SYMBOL: str = "square"
    MARKER_PUT_SYMBOL: str = "square"
    # SIZE:
    # Primary (largest OI)
    SIZE_FLOOR: int = 5
    SIZE_PEAK: int = 1000

    # Secondary (2nd largest OI) - ~30% of primary OI
    SIZE_FLOOR_2ND: int = 3
    SIZE_PEAK_2ND: int = 500

    # Tertiary (3rd largest OI) - ~17% of primary OI
    SIZE_FLOOR_3RD: int = 2
    SIZE_PEAK_3RD: int = 100
    # COLOR
    CALL_MARKER_TRANSPARENT: str = "rgba(38, 233, 40, 0.2)"
    PUT_MARKER_TRANSPARENT: str = "rgba(255, 0, 0, 0.2)"
    # CONNECTING LINES
    LINE_CALL_COLOR: str = "#75f542"
    LINE_PUT_COLOR: str = "#f54242"

    # CURRENT PRICE LINE
    CURRENT_PRICE_LINE_COLOR: str = "#00dbf4"

    # Annotations
    ANNOTATION_BG: str = "#515452"
    ANNOTATION_FONT_SIZE: int = 9

    # Volume highlight markers
    POSITIVE_COLOR: str = "#32a852"
    NEGATIVE_COLOR: str = "#de3557"


# ─── SPACING ────────────────────────────────────
NAV_GAP = "1rem"
NAV_MARGIN = "1rem"
PAGE_PADDING = "0.8rem"
ACTIVE_BG = ThemeColors.ACCENT
ACTIVE_BORDER_RADIUS = "2px"
ACTIVE_PADDING = "0.2rem 0.5rem"


# ─── PLOTLY DEFAULTS ─────────────────────────────────────────
# PLOTLY GRAPH DIMENSIONS (utils.py/viewer.py)
GRAPH_WIDTH: int = 1050
GRAPH_HEIGHT: int = 550

# Base Plotly layout template (**BASE_LAYOUT)
BASE_LAYOUT = {
    "plot_bgcolor": ThemeColors.BACKGROUND_COLOR,
    "paper_bgcolor": ThemeColors.PAPER_BACKGROUND_COLOR,
    "showlegend": False,
    "legend": {
        "x": 0.5,
        "y": 1.10,
        "xanchor": "center",
        "yanchor": "top",
        "orientation": "h",
        "font": {
            "family": ThemeColors.FONT_FAMILY,
            "size": ThemeColors.ANNOTATION_FONT_SIZE,
            "color": ThemeColors.TEXT_PRIMARY
        }
    },
    "xaxis": {
        "title": "Expiration Date",
        "showgrid": False,
        "showline": True,
        "linecolor": "#444444",
        "linewidth": 1,
        "tickangle": 38,
        "tickmode": "array",
        "tickfont": {
            "family": ThemeColors.FONT_FAMILY,
            "size": ThemeColors.EXPIRATION_DATES_FONT_SIZE,
            "color": ThemeColors.TEXT_PRIMARY
        }
    },
    "yaxis": {
        "title": "Strike",
        "showticklabels": True,
        "showgrid": False,
        "side": "left"
    },
    "yaxis2": {
        "title": "Open Interest",
        "title_font": {
            "family": ThemeColors.TITLE_FONT_FAMILY,
            "size": ThemeColors.TITLE_FONT_SIZE,
            "color": ThemeColors.TEXT_PRIMARY
        },
        "tickfont": {
            "family": ThemeColors.TITLE_FONT_FAMILY,
            "size": ThemeColors.TITLE_FONT_SIZE - 10,
            "color": ThemeColors.TEXT_PRIMARY
        },
        "side": "right",
        "overlaying": "y",
        "showline": True,
        "linecolor": "#444444",
        "linewidth": 0.5,
        "showgrid": False,
        "zeroline": False,
        "zerolinecolor": "rgba(136,136,136,0.25)",
        "zerolinewidth": 0.5
    },
    "barmode": "group",
    "margin": {"t": 80, "b": 40},
    "template": "plotly_dark"
}


def finalize_fig(fig: go.Figure, revision: str = None) -> go.Figure:
    """
    Apply global settings: size, background, font, and uirevision.
    """
    fig.update_layout(
        width=GRAPH_WIDTH,
        height=GRAPH_HEIGHT,
        paper_bgcolor=ThemeColors.BACKGROUND_COLOR,
        plot_bgcolor=ThemeColors.PAPER_BACKGROUND_COLOR,
        font={"color": ThemeColors.TEXT_PRIMARY, "family": ThemeColors.FONT_FAMILY},
        transition={"duration": 0},
        uirevision=revision
    )
    return fig


def build_option_chain_layout(*, symbol: str, full_name: Optional[str], last_price: float | None, idx: List[int], labels: List[str]) -> Dict[str, Any]:
    """
    Return layout kwargs for the option chain figure.
    """
    # Build the title parts
    parts = [symbol]

    if full_name and full_name != symbol:
        parts.append(full_name)

    if last_price is not None:
        parts.append(f"Last: ${last_price:.2f}")
    title = "  |  ".join(parts)

    # Shallow‐copy BASE_LAYOUT > we don’t touch the original
    layout: Dict[str, Any] = dict(BASE_LAYOUT)

    # Now copy & widen the X-axis sub‐dict
    xaxis: Dict[str, Any] = dict(layout["xaxis"])
    xaxis["tickvals"] = idx     # now allowed
    xaxis["ticktext"] = labels  # now allowed
    layout["xaxis"] = xaxis

    # Set the title
    layout["title"] = title
    return layout


def placeholder_fig(msg: str = "Select a row to preview the option chain") -> go.Figure:
    fig = go.Figure()
    fig.add_annotation(
        text=msg,
        x=0.5, y=0.5, xref="paper", yref="paper",
        showarrow=False,
        font=dict(size=22, family=ThemeColors.TITLE_FONT_FAMILY,
                  color=ThemeColors.TEXT_PRIMARY)
    )
    # faint background rectangle for style
    for i, h in enumerate([0.1, 0.25, 0.18, 0.3, 0.22]):
        fig.add_shape(
            type="rect",
            x0=0.15 + i * 0.12, x1=0.22 + i * 0.12,
            y0=0.2, y1=0.2 + h,
            xref="paper", yref="paper",
            line=dict(width=0),
            fillcolor="rgba(200,200,200,0.05)"
        )
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    fig.update_layout(title={"text": ""})

    finalize_fig(fig)  # apply global sizing/colors
    return fig


# ─── MARKET STRUCTURE REPORT Table Styling ────────────────────────────────────────────
# Base cell & header defaults
TABLE_STYLE_CELL: Dict[str, Any] = {
    "textAlign": "center",
    "fontSize": "16px",
    "padding": "8px",
    "fontFamily": ThemeColors.FONT_FAMILY,
    "color": ThemeColors.TEXT_PRIMARY,
    # IMPORTANT: transparent so per-cell rules (e.g., BULLISH/BEARISH) can show
    "backgroundColor": "transparent",
}

TABLE_STYLE_HEADER: Dict[str, Any] = {
    **TABLE_STYLE_CELL,
    "fontWeight": "bold",
    "fontSize": "18px",
    "backgroundColor": ThemeColors.PAPER_BACKGROUND_COLOR,
}

# Conditional styling by structure (standalone export)
TABLE_STYLE_DATA_CONDITIONAL: List[Dict[str, Any]] = [
    {
        "if": {"filter_query": '{structure} = "BULLISH"', "column_id": "structure"},
        "backgroundColor": "#32a852",  # green
        "color": "#ffffff",
        "fontWeight": "bold",
        "textAlign": "center",
    },
    {
        "if": {"filter_query": '{structure} = "BEARISH"', "column_id": "structure"},
        "backgroundColor": "#de3557",  # red
        "color": "#ffffff",
        "fontWeight": "bold",
        "textAlign": "center",
    },
]

# Table container sizing
TABLE_STYLE_TABLE: Dict[str, Any] = {
    "width": "100%",
    "maxHeight": "500px",
    "overflowY": "auto",
    "overflowX": "auto"
}

# ---- Internal building blocks for reliable precedence ----
# Make selection/active non-destructive so per-cell colors can show
_SELECTED_ACTIVE_RULES: List[Dict[str, Any]] = [
    {"if": {"state": "active"},   "border": "1px solid #8A2BE2"},
    {"if": {"state": "selected"}, "outline": "2px solid #8A2BE2"},
    # NOTE: do NOT set backgroundColor here, or it will paint over cell colors
]

# Optional zebra stripes (OFF by default)
_ROW_STRIPES: List[Dict[str, Any]] = [
    # {"if": {"row_index": "odd"},  "backgroundColor": "#606060"},
    # {"if": {"row_index": "even"}, "backgroundColor": "#595959"},
]

# Reset for the 'structure' column so broad row rules don’t bleed into it
_RESET_STRUCTURE_BG: Dict[str, Any] = {
    "if": {"column_id": "structure"},
    "backgroundColor": "transparent",
    "color": "inherit",
}

def market_structure_table_styles() -> Dict[str, Any]:
    """
    Returns a dict of style_table, style_cell, style_header, style_data_conditional
    with rule order ensuring BULLISH/BEARISH per-cell colors always win.
    """
    style_data_conditional: List[Dict[str, Any]] = []

    # 1) selection/active first (non-destructive)
    style_data_conditional += _SELECTED_ACTIVE_RULES

    # 2) any zebra stripes or broad row rules next (if enabled)
    style_data_conditional += _ROW_STRIPES

    # 3) reset 'structure' so it doesn't inherit broader row backgrounds
    style_data_conditional.append(_RESET_STRUCTURE_BG)

    # 4) finally, the per-cell BULL/BEAR rules that must win
    style_data_conditional += TABLE_STYLE_DATA_CONDITIONAL

    return {
        "style_table": TABLE_STYLE_TABLE,
        "style_cell": TABLE_STYLE_CELL,
        "style_header": TABLE_STYLE_HEADER,
        "style_data_conditional": style_data_conditional,
    }


# ─── UNUSUAL VOLUME REPORT Table Styling ────────────────────────────────────────────
UNUSUAL_STYLE_TABLE: Dict[str, Any] = {
    "width": "100%",
    "maxHeight": "600px",
    "overflowY": "auto",
    "overflowX": "auto",
}

UNUSUAL_STYLE_CELL: Dict[str, Any] = {
    "textAlign": "left",
    "padding": "8px",
    "fontSize": "14px",
    "whiteSpace": "normal",
    "height": "auto",
    "fontFamily": ThemeColors.FONT_FAMILY,
    "color": ThemeColors.TEXT_PRIMARY,
    # Keep a solid background for this table; it's separate from Market Structure
    "backgroundColor": ThemeColors.BACKGROUND_COLOR,
}

# Column-specific widths
UNUSUAL_STYLE_CELL_CONDITIONAL: List[Dict[str, Any]] = [
    {"if": {"column_id": "ticker"},           "width": "40px"},
    {"if": {"column_id": "expiration_date"},  "width": "60px"},
    {"if": {"column_id": "strike"},           "width": "60px"},
    {"if": {"column_id": "volume"},           "width": "40px"},
    {"if": {"column_id": "openInterest"},     "width": "20px"},
    {"if": {"column_id": "total_spent"},      "width": "70px"},
]

UNUSUAL_STYLE_HEADER: Dict[str, Any] = {
    "backgroundColor": ThemeColors.PAPER_BACKGROUND_COLOR,
    "fontWeight": "bold",
    "fontSize": "16px",
    "fontFamily": ThemeColors.FONT_FAMILY,
    "color": ThemeColors.TEXT_PRIMARY,
}

# Conditional formatting
UNUSUAL_STYLE_DATA_CONDITIONAL: List[Dict[str, Any]] = [
    # CALL vs PUT coloring in strike column
    {
        "if": {"column_id": "strike", "filter_query": '{strike} contains "CALL"'},
        "color": ThemeColors.LINE_CALL_COLOR
    },
    {
        "if": {"column_id": "strike", "filter_query": '{strike} contains "PUT"'},
        "color": ThemeColors.LINE_PUT_COLOR
    },

    # DTE heatmap on expiration_date
    *[
        {
            "if": {
                "filter_query": f'{{DTE}} > {low} && {{DTE}} <= {high}',
                "column_id": "expiration_date"
            },
            "backgroundColor": shade,
            "color": "white" if i < 7 else "black"
        }
        for i, (low, high, shade) in enumerate([
            (0,   3,  "#2f2ab8"),
            (3,   5,  "#423dba"),
            (5,   10, "#5754ba"),
            (10,  20, "#6765b8"),
            (20,  30, "#7674b5"),
            (30,  40, "#8b8ab5"),
            (40,  50, "#9f9eb8"),
            (50,  60, "#adadb8"),
            (60,  90, "#dedee0"),
        ])
    ],

    # total_spent thresholds
    {
        "if": {"column_id": "total_spent", "filter_query": "{total_spent} > 1000000"},
        "backgroundColor": "#e1ff00",
        "color": "black",
        "fontWeight": "bold"
    },
    {
        "if": {"column_id": "total_spent", "filter_query": "{total_spent} > 800000"},
        "backgroundColor": "#ecff5e",
        "color": "black",
        "fontWeight": "bold"
    },
    {
        "if": {"column_id": "total_spent", "filter_query": "{total_spent} > 500000"},
        "backgroundColor": "#eefc86",
        "color": "black",
        "fontWeight": "bold"
    },
]


# ─── INFO BOX TABLE STYLING ────────────────────────────────────────────────────────────
INFO_BOX_TABLE: Dict[str, Any] = {
    # container sizing
    "style_table": {
        "width": "100%",
        "maxHeight": f"{GRAPH_HEIGHT}px",
        "overflowY": "auto",
        "overflowX": "auto",
    },
    # simple cell styling for readability against dark background
    "style_cell": {
        "textAlign": "left",
        "padding": "6px",
        "fontSize": "12px",
        "fontFamily": ThemeColors.FONT_FAMILY,
        "color": ThemeColors.TEXT_PRIMARY,
        "backgroundColor": ThemeColors.BACKGROUND_COLOR,
        "whiteSpace": "normal",
    },
    # header row styling
    "style_header": {
        "backgroundColor": ThemeColors.PAPER_BACKGROUND_COLOR,
        "fontWeight": "bold",
        "fontSize": "14px",
        "fontFamily": ThemeColors.FONT_FAMILY,
        "color": ThemeColors.TEXT_PRIMARY,
    },
    "style_data_conditional": [
        # Keep these minimal so they don't fight per-cell colors elsewhere
        {"if": {"state": "active"},   "border": "1px solid #555"},
        {"if": {"state": "selected"}, "outline": "2px solid #666"},
    ]
}
