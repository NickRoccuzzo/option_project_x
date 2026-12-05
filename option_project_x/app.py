# File: option_project_x/app.py
#
# Every import is option_project_x.<...>, so the folder that CONTAINS
# option_project_x/ must be importable. From that folder:
#     python -m option_project_x.app
# Note: the app looks for options_*.db in the current working directory
# (scripts/db_utils.py), so run it from wherever your DB snapshots live.

import dash
import dash_bootstrap_components as dbc
from dash import Dash, html, dcc, Input, Output

from option_project_x.themes.app_theme import (
    ThemeColors, Fonts, css_root_block,
    NAV_GAP, NAV_MARGIN, PAGE_PADDING,
    ACTIVE_BG, ACTIVE_BORDER_RADIUS, ACTIVE_PADDING
)

# --- 1) Init Dash app ---
app = Dash(
    __name__,
    use_pages=True,
    pages_folder="pages",
    suppress_callback_exceptions=True,
    external_stylesheets=[dbc.themes.BOOTSTRAP],
)
server = app.server

# Theme values (colors, font sizes) as CSS custom properties on :root, so the
# stylesheets in assets/ can use var(--name). Values live in themes/app_theme.py.
# This adds one <style> block right after Dash's own stylesheets.
app.index_string = app.index_string.replace(
    "{%css%}",
    "{%css%}\n        <style>\n" + css_root_block() + "\n        </style>",
)

# --- 2) Layout with a clickable logo, nav placeholder, and page container ---
app.layout = html.Div([
    dcc.Location(id="url", refresh=False),

    # Navigation bar (populated by callback)
    html.Nav(
        id="page-nav",
        style={
            "display": "flex",
            "justifyContent": "center",
            "gap": NAV_GAP,
            "margin": NAV_MARGIN,
            "backgroundColor": ThemeColors.BACKGROUND_COLOR,
        }
    ),

    dash.page_container

], style={
    "backgroundColor": ThemeColors.BACKGROUND_COLOR,
    "color": ThemeColors.TEXT_PRIMARY,
    "padding": PAGE_PADDING,
    "fontFamily": Fonts.BODY,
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
        "fontSize": Fonts.NAV_LINK
    }

    # Loop through all registered pages
    for page in dash.page_registry.values():
    
        if page.get("hide_from_nav", False):
            continue
            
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

