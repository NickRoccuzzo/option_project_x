# File: option_project_x/app.py
import dash
from dash import Dash, html, dcc, Input, Output
from themes.app_theme import (
    ThemeColors, NAV_GAP, NAV_MARGIN, PAGE_PADDING,
    ACTIVE_BORDER, ACTIVE_BORDER_RADIUS, ACTIVE_PADDING
)

# --- 1) Init your app ---
app = Dash(
    __name__,
    use_pages=True,
    pages_folder="pages",
    suppress_callback_exceptions=True,
)
server = app.server

# --- 2) Put a Location component so we can read current URL ---
app.layout = html.Div([
    dcc.Location(id="url", refresh=False),
    html.H1(
        "Options93",
        style={
            "textAlign": "center",
            "fontSize": f"{ThemeColors.TITLE_FONT_SIZE}px",
            "color": ThemeColors.TEXT_PRIMARY,
            "fontFamily": ThemeColors.TITLE_FONT_FAMILY,
        }
    ),
    # nav will be populated by callback
    html.Nav(id="page-nav",
             style={
                 "display": "flex",
                 "gap": NAV_GAP,
                 "margin": NAV_MARGIN,
                 "backgroundColor": ThemeColors.BACKGROUND_COLOR,
             }
             ),
    dash.page_container,
], style={
    "backgroundColor": ThemeColors.BACKGROUND_COLOR,
    "color": ThemeColors.TEXT_PRIMARY,
    "padding": PAGE_PADDING,
    "fontFamily": ThemeColors.FONT_FAMILY,
})


# --- 3) Callback to rebuild nav with “active” box around the current page ---
@app.callback(
    Output("page-nav", "children"),
    Input("url", "pathname")
)
def update_nav(pathname):
    links = []
    items = [
        ("Viewer", "/"),
        ("Unusual Vol.", "/unusual"),
        ("Market Struct.", "/market-structure"),
        ("Notes", "/notes"),
    ]
    base_style = {
        "textDecoration": "none",
        "color": ThemeColors.TEXT_PRIMARY,
    }

    for label, href in items:
        # merge in active-box styles if this link matches current path
        style = base_style.copy()
        if pathname == href:
            style.update({
                "border": ACTIVE_BORDER,
                "borderRadius": ACTIVE_BORDER_RADIUS,
                "padding": ACTIVE_PADDING,
            })
        links.append(dcc.Link(label, href=href, style=style))
    return links


if __name__ == "__main__":
    app.run(debug=True)