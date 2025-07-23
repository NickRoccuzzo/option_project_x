import os
import dash
from dash import html, dcc, Input, Output, State

# Register this file as a Dash page
# It will be automatically picked up by the multipage router in app.py

dash.register_page(__name__, path='/notes', name='Notes')

# Path to the local notes file\NOTES_FILE = '93notes.txt'
NOTES_FILE = 'options93notes.txt'

def layout():
    # Load existing notes if the file exists
    if os.path.exists(NOTES_FILE):
        with open(NOTES_FILE, 'r', encoding='utf-8') as f:
            notes_content = f.read()
        description = None
    else:
        notes_content = ''
        description = html.P(
            "This page lets you keep a persistent notepad stored in a txt file --> 'options93notes.txt'.\n"
            "Simply write your notes below and click Save to write them to disk.",
            style={'fontStyle': 'italic', 'color': '#666'}
        )

    return html.Div([
        html.H2('Notes'),
        description or '',
        dcc.Textarea(
            id='notes-textarea',
            value=notes_content,
            style={
                'width': '100%',
                'height': '70vh',
                'fontFamily': 'monospace',
                'fontSize': '14px'
            }
        ),
        html.Br(),
        html.Button('Save', id='save-notes-button', n_clicks=0),
        html.Span(id='save-status', style={'marginLeft': '10px'})
    ], style={'padding': '20px', 'maxWidth': '800px', 'margin': '0 auto'})


# Callback to save notes to the local file
@dash.callback(
    Output('save-status', 'children'),
    Input('save-notes-button', 'n_clicks'),
    State('notes-textarea', 'value'),
    prevent_initial_call=True
)
def save_notes(n_clicks, text_value):
    try:
        with open(NOTES_FILE, 'w', encoding='utf-8') as f:
            f.write(text_value or '')
        return f"Saved at {dash.callback_context.triggered[0]['prop_id'].split('.')[0]}"
    except Exception as e:
        return f"Error saving notes: {e}"
