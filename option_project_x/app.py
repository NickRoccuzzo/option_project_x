# File: app.py

import dash
from dash import Dash, html

# 1) Pull in your theming “source of truth”
from themes.app_theme import ThemeColors
from themes.app_theme import ThemeColors, NAV_GAP, NAV_MARGIN, PAGE_PADDING

app = Dash(
    __name__,
    use_pages=True,
    pages_folder="pages",
    suppress_callback_exceptions=True,
)
server = app.server

# 2) Build your nav bar using ThemeColors
nav = html.Nav(
    [
        html.A("Viewer",        href="/",              className="nav-link"),
        html.A("Unusual Vol.",  href="/unusual",        className="nav-link"),
        html.A("Market Struct.",href="/market-structure", className="nav-link"),
        html.A("Notes",         href="/notes",          className="nav-link"),
    ],
    style={
        "display": "flex",
        "gap": NAV_GAP,
        "margin": NAV_MARGIN,
        "backgroundColor": ThemeColors.BACKGROUND_COLOR,
    }
)

# 3) Page layout, with colors, fonts, padding from ThemeColors
app.layout = html.Div(
    [
        html.H1(
            "Options93",
            style={
                "textAlign": "center",
                "fontSize": f"{ThemeColors.TITLE_FONT_SIZE}px",
                "color": ThemeColors.TEXT_PRIMARY,
                "fontFamily": ThemeColors.TITLE_FONT_FAMILY,
            }
        ),
        nav,
        dash.page_container,
    ],
    style={
        "backgroundColor": ThemeColors.BACKGROUND_COLOR,
        "color": ThemeColors.TEXT_PRIMARY,
        "padding": PAGE_PADDING,
        "fontFamily": ThemeColors.FONT_FAMILY,
    }
)

if __name__ == "__main__":
    app.run(debug=True)
