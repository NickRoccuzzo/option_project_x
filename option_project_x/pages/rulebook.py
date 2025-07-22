# File: pages/rulebook.py

import dash
from dash import html, dcc, Input, Output

dash.register_page(__name__, path='/rulebook', name='Rulebook')

# Your “commandments” for quick lookup
RULES = [
    {
        "title": "POSITIONING",
        "text": (
            "LONG -- 3Calls:1 Put, +Shares(Larger)\n"
            "SHORT -- 3Puts:1 Call, +Shares(Smaller)\n"
            "SELL once >30% profit, long or short side"
        )
    },
    {
        "title": "Date Handling",
        "text": (
            "Normalize all expiration dates to ISO format (YYYY‑MM‑DD) and UTC midnight.\n"
            "Compute business‑day DTE with `np.busday_count`."
        )
    },
    {
        "title": "DTE Color Bands",
        "text": (
            "**DTE ≤ 3**  → Dark Blue  \n"
            "**3 < DTE ≤ 5**  → Blue  \n"
            "**5 < DTE ≤ 10**  → Purple  \n"
            "…and so on, following your color scheme."
        )
    },
    # add more rules here…
]


def layout():
    return html.Div([
        html.H2("📚 Analysis Rulebook", style={'marginBottom': '1rem'}),

        dcc.Input(
            id='rule-search',
            placeholder='🔍 Search rules…',
            debounce=True,
            style={
                'width': '100%',
                'padding': '8px',
                'fontSize': '14px',
                'marginBottom': '1rem',
                'borderRadius': '4px',
                'border': '1px solid #ccc'
            }
        ),

        html.Div(id='rule-list')
    ], style={
        'maxWidth': '700px',
        'margin': '0 auto',
        'padding': '20px',
        'fontFamily': 'Arial, sans-serif'
    })


@dash.callback(
    Output('rule-list', 'children'),
    Input('rule-search', 'value')
)
def filter_rules(search):
    term = (search or '').lower().strip()
    matched = []

    for rule in RULES:
        if not term or term in rule['title'].lower() or term in rule['text'].lower():
            matched.append(
                html.Div([
                    html.H4(rule['title'], style={'marginBottom': '0.25rem'}),
                    html.P(rule['text'], style={'whiteSpace': 'pre-wrap', 'marginTop': 0})
                ], style={
                    'padding': '12px',
                    'border': '1px solid #ddd',
                    'borderRadius': '4px',
                    'marginBottom': '1rem',
                    'backgroundColor': '#fafafa'
                })
            )

    if not matched:
        return html.Div("No rules found.", style={'color': '#888', 'fontStyle': 'italic'})

    return matched