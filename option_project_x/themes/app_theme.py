# File: option_project_x/themes/app_theme.py
"""
Single source of truth for the app's fonts and colors.

  Fonts        - font families and sizes, one named role per kind of text.
  ThemeColors  - every color used by the pages, charts, tables and CSS.
  CSS_VARS     - the subset the stylesheets in assets/ need. app.py writes
                 these onto :root, and the .css files read them with var(--...).

To restyle something, change the value here; nothing else should hardcode a
color or font.
"""
from dataclasses import dataclass
import numpy as np                      # marker_sizes
import pandas as pd                     # marker_sizes
import plotly.graph_objects as go
from typing import Any, Dict, List, Optional


def px(size: int) -> str:
    """Turn a Fonts size (int, pixels) into a CSS string: px(11) -> '11px'."""
    return f"{size}px"


# ─── FONTS ─────────────────────────────────────────────────
# Sizes are ints in pixels. Plotly takes them as-is; for Dash/HTML style
# dicts wrap them with px(), e.g. {"fontSize": px(Fonts.CONTROL)}.
class Fonts:
    # Families
    BODY = "'Inter', 'Segoe UI', 'Roboto', 'Arial', sans-serif"    # page text, tables, chart text
    TITLE = "'Inter', 'Segoe UI', 'Roboto', 'Arial', sans-serif"   # chart axis titles, placeholder message
    ANNOTATION = "Arial, sans-serif"                                # top-volume callout boxes on the chain chart

    # Option chain chart (Plotly)
    AXIS_TICK = 13              # x-axis expiration dates
    AXIS_TITLE = 22             # "Open Interest" y2 axis title
    AXIS_TITLE_TICK = 12        # y2 axis tick labels (was AXIS_TITLE - 10)
    LEGEND = 9                  # chart legend
    CHART_TICKER = 22           # ticker in the chart title
    CHART_NAME = 14             # company name in the chart title
    LIVE_BADGE = 11             # "LIVE" badge in live-query chart titles
    CALLOUT_TOP = 11            # #1 top-volume callout box
    CALLOUT = 10                # #2 and #3 top-volume callout boxes
    PLACEHOLDER = 22            # "Select a row..." placeholder message

    # Page UI (Dash components)
    NAV_LINK = "1.0rem"         # top nav links (CSS string, not px)
    HINT = 10                   # small italic helper text, sidebar notes
    CONTROL = 11                # filter labels, inputs, dropdowns, status bar
    CHECKBOX = 13               # "Live Query" checkbox
    PANEL_TITLE = 14            # per-chart ticker label, "Node Filters" heading
    SECTION_TITLE = 16          # "Strike Nodes" / "Preview" headings
    MODAL_CODE = 15             # contract symbol in the click modal
    MODAL_LINK = 14             # Yahoo URL in the click modal

    # Tables
    TABLE_CELL = 16             # market structure table cells
    TABLE_HEADER = 18           # market structure table header
    UNUSUAL_CELL = 14           # unusual volume table cells
    UNUSUAL_HEADER = 16         # unusual volume table header
    INFO_CELL = 12              # info box table cells
    INFO_HEADER = 14            # info box table header
    NODES_CELL = 11             # strike nodes table cells
    NODES_HEADER = 10           # strike nodes table header

    # OHLCV price chart + slide-over (optional extra)
    OHLCV_EMPTY = 14            # "No OHLCV data" message
    OHLCV_TITLE = 13            # chart title
    OHLCV_SMALL = 11            # legend, range buttons, axis titles
    OHLCV_BUTTON = 12           # "Price Chart" button
    OVERLAY_TITLE = 15          # "Price History" overlay header
    OVERLAY_CLOSE = 13          # overlay close button


# ─── COLOR PALETTE ─────────────────────────────────────────
@dataclass(frozen=True)
class ThemeColors:

    # Old font names, kept so existing imports (e.g. market_structure.py)
    # keep working. New code should use Fonts.* instead.
    FONT_FAMILY = Fonts.BODY
    TITLE_FONT_FAMILY: str = Fonts.TITLE
    TITLE_FONT_SIZE: int = Fonts.AXIS_TITLE
    EXPIRATION_DATES_FONT_SIZE: int = Fonts.AXIS_TICK
    ANNOTATION_FONT_SIZE: int = Fonts.LEGEND

    ACCENT = "#223538"
    TEXT_PRIMARY: str = "#e8ebe8"
    TEXT_ON_DARK: str = "#ffffff"

    # PLOTLY GRAPH COLORS
    BACKGROUND_COLOR: str = "#020302"
    PAPER_BACKGROUND_COLOR: str = "#020302"
    AXIS_LINE: str = "#444444"
    ZERO_LINE: str = "rgba(136,136,136,0.25)"
    PLACEHOLDER_BARS: str = "rgba(200,200,200,0.05)"

    # OPEN-INTEREST Bar Graphs (OI)
    BAR_CALL_COLOR: str = "#54637a"
    BAR_PUT_COLOR: str = "#876c5b"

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

    # LARGEST-$-PREMIUM CONTRACT (one call + one put per chart, any rank)
    TOP_CALL_PREMIUM_COLOR: str = "#f5b342"                   # gold border
    TOP_CALL_PREMIUM_FILL: str = "rgba(245, 179, 66, 0.35)"   # gold fill
    TOP_PUT_PREMIUM_COLOR: str = "#b042f5"                    # purple border
    TOP_PUT_PREMIUM_FILL: str = "rgba(176, 66, 245, 0.35)"    # purple fill

    # CURRENT PRICE LINE
    CURRENT_PRICE_LINE_COLOR: str = "#00dbf4"

    # Annotations (top-volume callouts)
    ANNOTATION_BG: str = "#515452"
    CALLOUT_TOP_BG: str = "rgba(100, 180, 255, 0.95)"    # #1 ranked callout, light blue

    # Volume highlight markers, % change, BULLISH/BEARISH cells
    POSITIVE_COLOR: str = "#32a852"
    NEGATIVE_COLOR: str = "#de3557"

    # Highlighted expiry band on the chain chart, by structure
    STRUCTURE_BULL_SHADE: str = "rgba(50, 168, 82, 0.16)"
    STRUCTURE_BEAR_SHADE: str = "rgba(222, 53, 87, 0.16)"
    STRUCTURE_NEUTRAL_SHADE: str = "rgba(138, 43, 226, 0.12)"

    # Table text highlights (Unusual Volume, Nodes, flow markers)
    BULL_TEXT: str = "#7CFC98"          # call side / above spot / call-heavy
    BEAR_TEXT: str = "#FF8DA1"          # put side / below spot / put-heavy
    HIGHLIGHT: str = "#FFD700"          # gold: big premium, standout values
    HIGHLIGHT_ALT: str = "#FFA500"      # orange: second-tier highlight
    ON_HIGHLIGHT_TEXT: str = "#111111"  # text on a gold background
    SELECTION: str = "#8A2BE2"          # active/selected table cell border
    INFO_ACTIVE_BORDER: str = "#555"
    INFO_SELECTED_OUTLINE: str = "#666"

    # Inputs and status text (Home, Nodes sidebar)
    INPUT_BG: str = "#495057"
    INPUT_BORDER: str = "#495057"
    INPUT_TEXT: str = TEXT_ON_DARK
    DROPDOWN_INLINE_TEXT: str = "#000"  # text color set on dcc.Dropdown style (Nodes)
    LIVE_ACCENT: str = "#ff6b6b"        # Live Query checkbox, LIVE badge
    WARNING_TEXT: str = LIVE_ACCENT     # "Ignored ..." / "Skipped ..." status lines
    ERROR_TEXT: str = "red"
    STATUS_TEXT: str = "#6c757d"
    STATUS_BG: str = "rgba(108, 117, 125, 0.1)"
    STATUS_BORDER: str = "rgba(108, 117, 125, 0.2)"
    NOTE_TEXT: str = "#7a7a7a"          # Nodes sidebar note

    # BTO/STO flow markers
    FLOW_MIXED: str = "#9ca3af"
    FLOW_NO_DATA: str = "#555555"
    FLOW_MARKER_OUTLINE: str = "#1a1a1a"

    # Contract history chart (click modal on Home)
    HISTORY_PRICE_LINE: str = "rgba(92, 107, 255, 0.95)"
    HISTORY_PRICE_FILL: str = "rgba(92, 107, 255, 0.20)"
    HISTORY_VOLUME_BAR: str = "rgba(150, 150, 150, 0.70)"
    HISTORY_TOP_MARKER: str = "rgba(0, 200, 170, 0.95)"

    # OHLCV price chart + slide-over (optional extra)
    OHLCV_UP: str = "#26a69a"
    OHLCV_DOWN: str = "#ef5350"
    OHLCV_BG: str = "#1e1e2e"
    OHLCV_PLOT_BG: str = "#181825"
    OHLCV_TEXT: str = "#cdd6f4"
    OHLCV_MUTED_TEXT: str = "#a6adc8"
    OHLCV_BORDER: str = "#313244"
    OHLCV_BUTTON_BORDER: str = "#45475a"
    OHLCV_TITLE_ACCENT: str = "#cba6f7"
    OHLCV_OVERLAY_SHADOW: str = "rgba(0,0,0,0.55)"

    # CSS: dropdowns (assets/dropdown-styles.css)
    DROPDOWN_BG: str = "#495057"
    DROPDOWN_BORDER: str = "#6c757d"
    DROPDOWN_TEXT: str = TEXT_ON_DARK
    DROPDOWN_ICON: str = "#adb5bd"
    DROPDOWN_MENU_BG: str = "#343a40"
    DROPDOWN_MENU_SHADOW: str = "rgba(0, 0, 0, 0.3)"
    DROPDOWN_OPTION_HOVER: str = "#495057"
    DROPDOWN_OPTION_SELECTED: str = "#6c757d"

    # CSS: panels and dash tables (assets/panel_styles.css)
    PANEL_BORDER: str = "#444"
    PANEL_BG: str = "#3a3f44"
    PANEL_SHADOW: str = "rgba(0,0,0,0.27)"
    PANEL_SHADOW_HOVER: str = "rgba(0,0,0,0.45)"
    PANEL_HOVER_OUTLINE: str = "rgba(34, 53, 56, .60)"   # ACCENT at 60%
    PANEL_FOCUS_OUTLINE: str = "rgba(18,89,243,0.72)"
    TABLE_ROW_TINT: str = "rgba(0, 0, 0, 0.15)"
    TABLE_ROW_HOVER_TINT: str = "rgba(0, 0, 0, 0.25)"
    TABLE_HEADER_BG: str = "#2d3238"

    # Unusual Volume table: DTE heatmap text and total_spent tiers
    # (the DTE shade list itself sits with UNUSUAL_STYLE_DATA_CONDITIONAL below)
    HEATMAP_TEXT_LIGHT: str = "white"
    HEATMAP_TEXT_DARK: str = "black"
    SPENT_1M: str = "#e1ff00"
    SPENT_800K: str = "#ecff5e"
    SPENT_500K: str = "#eefc86"

    # Unusual Volume table: Volume cell background by Vol/OI multiplier tier
    # (4-10x stays plain). Teal, so it doesn't clash with the premium yellows
    # or the blue/purple expiry heatmap.
    VOL_TIER_1_BG: str = "#1f4e4a"      # 10-20x
    VOL_TIER_2_BG: str = "#1f8a7e"      # 20-40x
    VOL_TIER_3_BG: str = "#2ee6c9"      # 40x and up


# ─── CSS CUSTOM PROPERTIES ─────────────────────────────────
# app.py writes these onto :root; assets/*.css read them with var(--name).
CSS_VARS: Dict[str, str] = {
    # dropdown-styles.css
    "--dropdown-bg": ThemeColors.DROPDOWN_BG,
    "--dropdown-border": ThemeColors.DROPDOWN_BORDER,
    "--dropdown-text": ThemeColors.DROPDOWN_TEXT,
    "--dropdown-icon": ThemeColors.DROPDOWN_ICON,
    "--dropdown-menu-bg": ThemeColors.DROPDOWN_MENU_BG,
    "--dropdown-menu-shadow": ThemeColors.DROPDOWN_MENU_SHADOW,
    "--dropdown-option-hover": ThemeColors.DROPDOWN_OPTION_HOVER,
    "--dropdown-option-selected": ThemeColors.DROPDOWN_OPTION_SELECTED,
    "--font-size-control": px(Fonts.CONTROL),
    # panel_styles.css
    "--panel-border": ThemeColors.PANEL_BORDER,
    "--panel-bg": ThemeColors.PANEL_BG,
    "--panel-shadow": ThemeColors.PANEL_SHADOW,
    "--panel-shadow-hover": ThemeColors.PANEL_SHADOW_HOVER,
    "--panel-hover-outline": ThemeColors.PANEL_HOVER_OUTLINE,
    "--panel-focus-outline": ThemeColors.PANEL_FOCUS_OUTLINE,
    "--table-row-tint": ThemeColors.TABLE_ROW_TINT,
    "--table-row-hover-tint": ThemeColors.TABLE_ROW_HOVER_TINT,
    "--table-header-bg": ThemeColors.TABLE_HEADER_BG,
}


def css_root_block() -> str:
    """CSS_VARS as a ':root { ... }' rule, for app.py's index_string."""
    lines = "\n".join(f"    {k}: {v};" for k, v in CSS_VARS.items())
    return ":root {\n" + lines + "\n}"


# ─── SPACING ────────────────────────────────────
NAV_GAP = "1rem"
NAV_MARGIN = "1rem"
PAGE_PADDING = "0.8rem"
ACTIVE_BG = ThemeColors.ACCENT
ACTIVE_BORDER_RADIUS = "2px"
ACTIVE_PADDING = "0.2rem 0.5rem"


# ─── MARKER SIZING ───────────────────────────────────────────
# ADDED — shared by utils.make_option_chain_figure() and
# live_query.make_live_option_chain_figure(). Both files previously carried
# their own identical copy of a two-series `_pair_sizes()` helper; this
# replaces both.

def marker_sizes(call_1st, put_1st, call_2nd, put_2nd, *,
                 floor: float = None, peak: float = None,
                 secondary_ratio: float = 0.85, scale: str = "linear"):
    """
    One shared normalization across ALL FOUR marker series.

    THE BUG THIS FIXES
    ------------------
    Primary and secondary markers used to be normalized independently, each
    against its own min/max and its own peak (SIZE_PEAK=1000 vs
    SIZE_PEAK_2ND=500). Marker size was therefore not comparable between the
    two series. Because the markers use sizemode="area" — where Plotly
    renders diameter proportional to sqrt(size) — the largest secondary
    marker was structurally capped at

        sqrt(500) / sqrt(1000) = 0.707

    of the largest primary marker's diameter, no matter how much bigger its
    underlying value was. A 2nd-rank contract holding the largest premium on
    the entire chain drew SMALLER than a 1st-rank contract holding a third of
    it. (Observed on ONDS 2028-01-21: the $30 put at $34.7M premium rendered
    at 22.4px while the $5 put at $14.1M rendered at 31.6px.)

    Normalizing all four series against one pool means one value maps to one
    size everywhere on the chart.

    PARAMETERS
    ----------
    secondary_ratio
        Keeps 2nd-rank markers visually subordinate WITHOUT capping them. It
        scales size, so diameter shrinks by sqrt(secondary_ratio) — 0.85
        gives ~92% diameter, enough to read rank alongside the dotted
        connector line and 0.5 trace opacity, while preserving ordering.
        Lower it toward 0.7 if you want 2nd-rank markers more clearly
        subordinate; 1.0 disables the distinction entirely.

    scale
        "linear" (default) keeps marker AREA proportional to value, which is
        what sizemode="area" expects and the correct encoding for comparing
        magnitudes.
        "log" compresses heavy tails so mid-range markers stay visible, but
        area then tracks log(value) — read it as rank, not as size. Premium
        spans ~4 orders of magnitude on a typical chain (OI spans ~2), so
        linear Premium view legitimately renders one large marker and a field
        of small ones. That is the data being skewed, not a sizing fault.
    """
    floor = ThemeColors.SIZE_FLOOR if floor is None else floor
    peak = ThemeColors.SIZE_PEAK if peak is None else peak

    arrs = [pd.to_numeric(s, errors="coerce").fillna(0).astype(float).values
            for s in (call_1st, put_1st, call_2nd, put_2nd)]
    lens = [len(a) for a in arrs]
    all_vals = np.concatenate(arrs) if arrs else np.array([])

    # Everything zero/empty => flat floor sizes, same as the old helper did.
    if all_vals.size == 0 or np.nanmax(all_vals) <= 0:
        return tuple(np.full(n, floor, dtype=float) for n in lens)

    vals = np.log1p(np.clip(all_vals, 0, None)) if scale == "log" else all_vals

    mi = float(np.nanmin(vals))
    ma = float(np.nanmax(vals))
    # everything identical but non-zero => treat as "maxed"
    norm = np.ones_like(vals) if ma == mi else (vals - mi) / (ma - mi)

    sizes = floor + norm * (peak - floor)

    out, i = [], 0
    for n in lens:
        out.append(sizes[i:i + n])
        i += n
    call_1, put_1, call_2, put_2 = out
    return call_1, put_1, call_2 * secondary_ratio, put_2 * secondary_ratio


# ─── LARGEST-PREMIUM MARKER COLORS ───────────────────────────
# Shared by utils.make_option_chain_figure() and
# live_query.make_live_option_chain_figure().

def top_premium_marker_colors(prem_1st, prem_2nd, strike_1st, strike_2nd, *,
                              fill: str, line: str, top_fill: str, top_line: str):
    """
    Per-point marker colors for one side (calls or puts) of the chain chart.

    Finds the single contract with the largest $ premium across BOTH the
    1st- and 2nd-rank series (only points that are actually plotted, i.e.
    have a strike) and gives it top_fill / top_line. Every other point keeps
    fill / line. Works the same in OI and Premium view, because it always
    ranks on premium, never on the sizing series.

    Returns (fill_1st, line_1st, fill_2nd, line_2nd) as lists, ready for
    marker.color and marker.line.color. If nothing has premium > 0, every
    point keeps the normal colors.
    """
    def _clean(prem, strike):
        p = pd.to_numeric(pd.Series(prem), errors="coerce").fillna(0).to_numpy(dtype=float)
        k = pd.to_numeric(pd.Series(strike), errors="coerce").fillna(0).to_numpy(dtype=float)
        return np.where(k > 0, p, 0.0)      # unplotted points can't win

    p1, p2 = _clean(prem_1st, strike_1st), _clean(prem_2nd, strike_2nd)
    fill_1, line_1 = [fill] * len(p1), [line] * len(p1)
    fill_2, line_2 = [fill] * len(p2), [line] * len(p2)

    best_1 = p1.max() if p1.size else 0.0
    best_2 = p2.max() if p2.size else 0.0
    if max(best_1, best_2) <= 0:
        return fill_1, line_1, fill_2, line_2

    if best_1 >= best_2:                    # tie goes to the 1st-rank marker
        i = int(p1.argmax())
        fill_1[i], line_1[i] = top_fill, top_line
    else:
        i = int(p2.argmax())
        fill_2[i], line_2[i] = top_fill, top_line
    return fill_1, line_1, fill_2, line_2


# ─── PLOTLY DEFAULTS ─────────────────────────────────────────
# PLOTLY GRAPH DIMENSIONS (utils.py/viewer.py)
GRAPH_WIDTH: int = 1050
GRAPH_HEIGHT: int = 550

# Home page (viewer.py) only: the chart fills the page width, at these heights.
# Nodes and Unusual Volume previews keep GRAPH_WIDTH x GRAPH_HEIGHT.
VIEWER_CHART_HEIGHT_SINGLE: int = 700    # one ticker searched
VIEWER_CHART_HEIGHT_MULTI: int = 600     # several tickers, stacked
VIEWER_CHART_WIDTH: str = "75%"          # chart panel width on Home, centered
VIEWER_TITLE_X: float = 0.5              # chart title position on Home (0 = left, 0.5 = centered)

# Unusual Volume page: share of the row the table takes; the preview gets the rest.
UNUSUAL_TABLE_SHARE: str = "50%"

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
            "family": Fonts.BODY,
            "size": Fonts.LEGEND,
            "color": ThemeColors.TEXT_PRIMARY
        }
    },
    "xaxis": {
        "title": "Expiration Date",
        "showgrid": False,
        "showline": True,
        "linecolor": ThemeColors.AXIS_LINE,
        "linewidth": 1,
        "tickangle": 38,
        "tickmode": "array",
        "tickfont": {
            "family": Fonts.BODY,
            "size": Fonts.AXIS_TICK,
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
            "family": Fonts.TITLE,
            "size": Fonts.AXIS_TITLE,
            "color": ThemeColors.TEXT_PRIMARY
        },
        "tickfont": {
            "family": Fonts.TITLE,
            "size": Fonts.AXIS_TITLE_TICK,
            "color": ThemeColors.TEXT_PRIMARY
        },
        "side": "right",
        "overlaying": "y",
        "showline": True,
        "linecolor": ThemeColors.AXIS_LINE,
        "linewidth": 0.5,
        "showgrid": False,
        "zeroline": False,
        "zerolinecolor": ThemeColors.ZERO_LINE,
        "zerolinewidth": 0.5
    },
    "barmode": "group",
    "margin": {"t": 80, "b": 40},
    "template": "plotly_dark"
}


def fit_to_container(fig: go.Figure, title_x: float | None = None) -> go.Figure:
    """
    Undo finalize_fig's fixed GRAPH_WIDTH x GRAPH_HEIGHT so the figure fills
    whatever dcc.Graph it sits in (and resizes with the window). Used by the
    Home page only; the dcc.Graph's style sets the actual height.
    """
    fig.update_layout(width=None, height=None, autosize=True)
    if title_x is not None:
        fig.update_layout(title_x=title_x)
    return fig


def finalize_fig(fig: go.Figure, revision: str = None) -> go.Figure:
    """
    Apply global settings: size, background, font, and uirevision.
    """
    fig.update_layout(
        width=GRAPH_WIDTH,
        height=GRAPH_HEIGHT,
        paper_bgcolor=ThemeColors.BACKGROUND_COLOR,
        plot_bgcolor=ThemeColors.PAPER_BACKGROUND_COLOR,
        font={"color": ThemeColors.TEXT_PRIMARY, "family": Fonts.BODY},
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
        font=dict(size=Fonts.PLACEHOLDER, family=Fonts.TITLE,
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
            fillcolor=ThemeColors.PLACEHOLDER_BARS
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
    "fontSize": px(Fonts.TABLE_CELL),
    "padding": "8px",
    "fontFamily": Fonts.BODY,
    "color": ThemeColors.TEXT_PRIMARY,
    # IMPORTANT: transparent so per-cell rules (e.g., BULLISH/BEARISH) can show
    "backgroundColor": "transparent",
}

TABLE_STYLE_HEADER: Dict[str, Any] = {
    **TABLE_STYLE_CELL,
    "fontWeight": "bold",
    "fontSize": px(Fonts.TABLE_HEADER),
    "backgroundColor": ThemeColors.PAPER_BACKGROUND_COLOR,
}

# Conditional styling by structure (standalone export)
TABLE_STYLE_DATA_CONDITIONAL: List[Dict[str, Any]] = [
    {
        "if": {"filter_query": '{structure} = "BULLISH"', "column_id": "structure"},
        "backgroundColor": ThemeColors.POSITIVE_COLOR,  # green
        "color": ThemeColors.TEXT_ON_DARK,
        "fontWeight": "bold",
        "textAlign": "center",
    },
    {
        "if": {"filter_query": '{structure} = "BEARISH"', "column_id": "structure"},
        "backgroundColor": ThemeColors.NEGATIVE_COLOR,  # red
        "color": ThemeColors.TEXT_ON_DARK,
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
    {"if": {"state": "active"},   "border": f"1px solid {ThemeColors.SELECTION}"},
    {"if": {"state": "selected"}, "outline": f"2px solid {ThemeColors.SELECTION}"},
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
    "fontSize": px(Fonts.UNUSUAL_CELL),
    "whiteSpace": "normal",
    "height": "auto",
    "fontFamily": Fonts.BODY,
    "color": ThemeColors.TEXT_PRIMARY,
    # Keep a solid background for this table; it's separate from Market Structure
    "backgroundColor": ThemeColors.BACKGROUND_COLOR,
}

# Column widths for the visible columns, as shares of the table (sum to 100%).
# Every visible column needs one, or the unsized column soaks up the slack.
UNUSUAL_STYLE_CELL_CONDITIONAL: List[Dict[str, Any]] = [
    {"if": {"column_id": "ticker"},           "width": "12%"},
    {"if": {"column_id": "expiration_date"},  "width": "17%", "whiteSpace": "nowrap"},
    {"if": {"column_id": "side"},             "width": "10%"},
    {"if": {"column_id": "strike"},           "width": "13%"},
    {"if": {"column_id": "volume"},           "width": "17%"},
    {"if": {"column_id": "openInterest"},     "width": "13%"},
    {"if": {"column_id": "total_spent_fmt"},  "width": "18%"},
]

# Same idea for the Relative to Chain view (one row per ticker + side).
UNUSUAL_RELATIVE_CELL_CONDITIONAL: List[Dict[str, Any]] = [
    {"if": {"column_id": "ticker"},           "width": "13%"},
    {"if": {"column_id": "side"},             "width": "10%"},
    {"if": {"column_id": "legs"},             "width": "9%"},
    {"if": {"column_id": "volume"},           "width": "17%"},
    {"if": {"column_id": "total_spent_fmt"},  "width": "17%"},
    {"if": {"column_id": "chain_prem_fmt"},   "width": "17%"},
    {"if": {"column_id": "vs_chain"},         "width": "17%"},
]

UNUSUAL_STYLE_HEADER: Dict[str, Any] = {
    "backgroundColor": ThemeColors.PAPER_BACKGROUND_COLOR,
    "fontWeight": "bold",
    "fontSize": px(Fonts.UNUSUAL_HEADER),
    "fontFamily": Fonts.BODY,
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
            "color": ThemeColors.HEATMAP_TEXT_LIGHT if i < 7 else ThemeColors.HEATMAP_TEXT_DARK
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

    # total_spent thresholds, shown on the Premium column (total_spent_fmt).
    # Lowest tier first: when several rules match, the LAST one wins, so the
    # >$1M color has to come last to show on $1M+ rows.
    {
        "if": {"column_id": "total_spent_fmt", "filter_query": "{total_spent} > 500000"},
        "backgroundColor": ThemeColors.SPENT_500K,
        "color": ThemeColors.HEATMAP_TEXT_DARK,
        "fontWeight": "bold"
    },
    {
        "if": {"column_id": "total_spent_fmt", "filter_query": "{total_spent} > 800000"},
        "backgroundColor": ThemeColors.SPENT_800K,
        "color": ThemeColors.HEATMAP_TEXT_DARK,
        "fontWeight": "bold"
    },
    {
        "if": {"column_id": "total_spent_fmt", "filter_query": "{total_spent} > 1000000"},
        "backgroundColor": ThemeColors.SPENT_1M,
        "color": ThemeColors.HEATMAP_TEXT_DARK,
        "fontWeight": "bold"
    },

    # Volume cell by Vol/OI multiplier tier (the Mult column is hidden)
    {
        "if": {"column_id": "volume", "filter_query": '{unusualness} = "10-20x"'},
        "backgroundColor": ThemeColors.VOL_TIER_1_BG,
        "color": ThemeColors.TEXT_ON_DARK,
    },
    {
        "if": {"column_id": "volume", "filter_query": '{unusualness} = "20-40x"'},
        "backgroundColor": ThemeColors.VOL_TIER_2_BG,
        "color": ThemeColors.TEXT_ON_DARK,
        "fontWeight": "bold"
    },
    {
        "if": {"column_id": "volume",
               "filter_query": '{unusualness} = "40-60x" || {unusualness} = "60x"'},
        "backgroundColor": ThemeColors.VOL_TIER_3_BG,
        "color": ThemeColors.HEATMAP_TEXT_DARK,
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
        "fontSize": px(Fonts.INFO_CELL),
        "fontFamily": Fonts.BODY,
        "color": ThemeColors.TEXT_PRIMARY,
        "backgroundColor": ThemeColors.BACKGROUND_COLOR,
        "whiteSpace": "normal",
    },
    # header row styling
    "style_header": {
        "backgroundColor": ThemeColors.PAPER_BACKGROUND_COLOR,
        "fontWeight": "bold",
        "fontSize": px(Fonts.INFO_HEADER),
        "fontFamily": Fonts.BODY,
        "color": ThemeColors.TEXT_PRIMARY,
    },
    "style_data_conditional": [
        # Keep these minimal so they don't fight per-cell colors elsewhere
        {"if": {"state": "active"},   "border": f"1px solid {ThemeColors.INFO_ACTIVE_BORDER}"},
        {"if": {"state": "selected"}, "outline": f"2px solid {ThemeColors.INFO_SELECTED_OUTLINE}"},
    ]
}