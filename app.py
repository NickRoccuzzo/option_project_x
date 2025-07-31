# File: app.py

import dash
from dash import Dash, html, dcc, Input, Output

from themes.app_theme import (
    ThemeColors,
    NAV_GAP, NAV_MARGIN, PAGE_PADDING,
    ACTIVE_BG, ACTIVE_BORDER_RADIUS, ACTIVE_PADDING
)

# --- 1) Init your Dash app ---
app = Dash(
    __name__,
    use_pages=True,
    pages_folder="pages",
    suppress_callback_exceptions=True,
)
server = app.server

# --- 2) Layout with a clickable logo, nav placeholder, and page container ---
app.layout = html.Div([
    dcc.Location(id="url", refresh=False),

    # H1 with a linked logo image that takes you home on click
    html.H1(
        dcc.Link(
            html.Img(
                src="/assets/TitlePage.png",
                style={
                    "display": "block",
                    "margin": "0 0 0.5px 0",
                    "maxWidth": "275px",  # never wider than this
                    "width": "90%",  # but shrink down if needed
                    "height": "auto",  # preserve aspect ratio
                    "cursor": "pointer"
                }
            ),
            href="/",
            style={"textDecoration": "none"},
        ),
        style={
            "textAlign": "left",
            "fontSize": f"{ThemeColors.TITLE_FONT_SIZE}px",
            "color": ThemeColors.TEXT_PRIMARY,
            "fontFamily": ThemeColors.TITLE_FONT_FAMILY,
        }
    ),

    # Navigation directions
    html.P(
        "Select Page or Use [Shift + ←/→] to switch",
        style={"marginTop": 0, "marginRight": 0, "marginBottom": "9px", "marginLeft": "20px", "fontSize": "10px"}
    ),

    # Navigation bar (populated by callback)
    html.Nav(
        id="page-nav",
        style={
            "display": "flex",
            "gap": NAV_GAP,
            "margin": NAV_MARGIN,
            "backgroundColor": ThemeColors.BACKGROUND_COLOR,
        }
    ),

    # Where page content gets rendered
    dash.page_container

], style={
    "backgroundColor": ThemeColors.BACKGROUND_COLOR,
    "color": ThemeColors.TEXT_PRIMARY,
    "padding": PAGE_PADDING,
    "fontFamily": ThemeColors.FONT_FAMILY,
})


# --- 3) Callback to build the nav bar and highlight the active page ---
@app.callback(
    Output("page-nav", "children"),
    Input("url", "pathname")
)
def update_nav(pathname):
    links = []
    base_style = {
        "textDecoration": "none",
        "color": ThemeColors.TEXT_PRIMARY,
        "fontSize": "0.8rem"
    }

    # Loop through all registered pages
    for page in dash.page_registry.values():
        label = page["name"]
        href = page["relative_path"]

        style = base_style.copy()
        if pathname == href:
            style.update({
                "backgroundColor": ACTIVE_BG,
                "borderRadius": ACTIVE_BORDER_RADIUS,
                "padding": ACTIVE_PADDING,
            })

        links.append(
            dcc.Link(label, href=href, style=style)
        )

    return links


if __name__ == "__main__":
    app.run(debug=True)

