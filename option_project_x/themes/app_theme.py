from dataclasses import dataclass
import plotly.graph_objects as go
from typing import Any, Dict, List, Union

# Overall graph dimensions
GRAPH_WIDTH: int = 1000
GRAPH_HEIGHT: int = 500
NAV_GAP = "1rem"
NAV_MARGIN = "1.5rem"
PAGE_PADDING = "1.5rem"


@dataclass(frozen=True)
class ThemeColors:
    # Background colors
    BACKGROUND_COLOR: str = "#0d0b0c"
    PAPER_BACKGROUND_COLOR: str = "#0d0b0c"

    # Primary text
    TEXT_PRIMARY: str = "#e8ebe8"
    TEXT_ON_DARK: str = "#ffffff"

    # OI Font/Sizing
    FONT_FAMILY: str = "Arial, sans-serif"
    TITLE_FONT_FAMILY: str = "Times New Roman, serif"
    TITLE_FONT_SIZE: int = 20

    # Marker sizing
    SIZE_FLOOR: int = 10
    SIZE_PEAK: int = 500

    # Line & marker symbols
    LINE_CALL_COLOR: str = "#75f542"
    LINE_PUT_COLOR: str = "#f54242"
    MARKER_CALL_SYMBOL: str = "square"
    MARKER_PUT_SYMBOL: str = "square"
    TRANSPARENT: str = "rgba(0,0,0,0)"

    # Bar colors
    BAR_CALL_COLOR: str = "#435744"
    BAR_PUT_COLOR: str = "#593636"

    # Price line
    CURRENT_PRICE_LINE_COLOR: str = "#00dbf4"

    # Annotations
    ANNOTATION_BG: str = "#515452"
    ANNOTATION_FONT_SIZE: int = 12

    # Volume highlight markers
    POSITIVE_COLOR: str = "#32a852"
    NEGATIVE_COLOR: str = "#de3557"


# Base Plotly layout template you can .update_layout(**BASE_LAYOUT)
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
            "size": ThemeColors.ANNOTATION_FONT_SIZE + 4,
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
        "zeroline": True,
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
        plot_bgcolor=ThemeColors.BACKGROUND_COLOR,
        font={"color": ThemeColors.TEXT_PRIMARY, "family": ThemeColors.FONT_FAMILY},
        transition={"duration": 0},
        uirevision=revision
    )
    return fig


def build_option_chain_layout(
    *, symbol: str, last_price: float | None, idx: List[int], labels: List[str]) -> Dict[str, Any]:
    """
    Return layout kwargs for the option chain figure.
    """
    title = f"{symbol} Option Chain"
    if last_price is not None:
        title += f" | Last: ${last_price:.2f}"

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

