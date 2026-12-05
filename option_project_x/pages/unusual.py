import logging

import dash
import pandas as pd
import sqlite3

from dash import html, dcc, Input, Output, State
from dash import dash_table
from dash.dash_table.Format import Format, Group, Scheme, Symbol

from option_project_x.scripts.utils import make_option_chain_figure, format_money_3sig
from option_project_x.scripts.db_utils import get_latest_db
from option_project_x.themes.app_theme import (
    UNUSUAL_STYLE_TABLE,
    UNUSUAL_STYLE_CELL,
    UNUSUAL_STYLE_CELL_CONDITIONAL,
    UNUSUAL_RELATIVE_CELL_CONDITIONAL,
    UNUSUAL_STYLE_HEADER,
    UNUSUAL_STYLE_DATA_CONDITIONAL,
    placeholder_fig,
    fit_to_container,
    GRAPH_HEIGHT,
    UNUSUAL_TABLE_SHARE,
    ThemeColors,
    Fonts,
    px,
)

dash.register_page(__name__, path="/unusual", name="Unusual Volume", hide_from_nav=False)

logger = logging.getLogger(__name__)

MONEY_FMT = Format(
    symbol=Symbol.yes,
    symbol_prefix="$",
    group=Group.yes,
    group_delimiter=",",
    scheme=Scheme.fixed,
    precision=0,
)

# Big Premium preset: $800K+ spent on legs at least 30 days from expiration
BIG_PREMIUM_MIN_SPENT = 800_000
BIG_PREMIUM_MIN_DTE = 30

BIG_PREMIUM_BTN_STYLE = {
    "padding": "8px 16px",
    "marginRight": "12px",
    "borderRadius": "4px",
    "border": f"1px solid {ThemeColors.HIGHLIGHT}",
    "backgroundColor": "transparent",
    "color": ThemeColors.HIGHLIGHT,
    "fontWeight": "bold",
    "cursor": "pointer",
}

BIG_PREMIUM_BTN_ACTIVE_STYLE = {
    **BIG_PREMIUM_BTN_STYLE,
    "backgroundColor": ThemeColors.HIGHLIGHT,
    "color": ThemeColors.ON_HIGHLIGHT_TEXT,
    "boxShadow": f"0 0 8px {ThemeColors.HIGHLIGHT}",
}

BIG_PREMIUM_BTN_LABEL = "\U0001F4B0 Big Premium ($800K+, 30+ DTE)"
BIG_PREMIUM_BTN_LABEL_ACTIVE = BIG_PREMIUM_BTN_LABEL + " \u2713"

# One-line description shown above the controls, per view. Edit freely.
PAGE_CAPTION = (
    "Contracts trading far above their open interest, sorted by premium spent. "
    "Volume is shaded by how unusual it is (darker teal 10x, brightest 40x+)."
)
RELATIVE_CAPTION = (
    "Unusual premium per ticker and side, measured against the premium already "
    "open on that side of its whole chain. Hover a ticker for its biggest leg."
)

# The two views, picked with the switch next to Big Premium.
VIEW_PREMIUM = "premium"
VIEW_RELATIVE = "relative"

# The tables show these text columns; sorting on them uses the numbers behind.
DISPLAY_TO_NUMERIC = {"total_spent_fmt": "total_spent", "chain_prem_fmt": "chain_prem"}

# ── By Premium view (one row per unusual contract) ───────────────────────────
# Columns kept in the data but not shown. Styles, filters, the DTE tooltip and
# sorting still use them.
HIDDEN_COLUMNS = ["DTE", "spot_price", "strike_pct", "lean", "vol_oi",
                  "unusualness", "total_spent"]
PREMIUM_DEFAULT_SORT = [
    {"column_id": "expiration_date", "direction": "asc"},
    {"column_id": "total_spent_fmt", "direction": "desc"},
]

PREMIUM_COLUMNS = [
    {"name": "Ticker",     "id": "ticker"},
    {"name": "Expiry",     "id": "expiration_date", "type": "datetime"},
    {"name": "DTE",        "id": "DTE",        "type": "numeric"},
    {"name": "Side",       "id": "side"},
    {
        "name": "Strike",
        "id": "strike",
        "type": "numeric",
        "format": Format(scheme=Scheme.fixed, precision=2),
    },
    {
        "name": "Spot",
        "id": "spot_price",
        "type": "numeric",
        "format": Format(scheme=Scheme.fixed, precision=2),
    },
    {
        "name": "Strk Δ%",
        "id": "strike_pct",
        "type": "numeric",
        "format": Format(scheme=Scheme.fixed, precision=2),
    },
    {"name": "Lean", "id": "lean"},
    {
        "name": "Volume",
        "id": "volume",
        "type": "numeric",
        "format": Format(group=Group.yes),
    },
    {
        "name": "OI",
        "id": "openInterest",
        "type": "numeric",
        "format": Format(group=Group.yes),
    },
    {
        "name": "Vol/OI",
        "id": "vol_oi",
        "type": "numeric",
        "format": Format(scheme=Scheme.fixed, precision=1),
    },
    {"name": "Mult",       "id": "unusualness"},
    {"name": "Premium", "id": "total_spent_fmt"},
    # Number behind Premium (hidden)
    {
        "name": "Premium (raw)",
        "id": "total_spent",
        "type": "numeric",
        "format": MONEY_FMT,
    },
]

# ── Relative to Chain view (one row per ticker + side) ──────────────────────
# A ticker-side needs at least this much unusual premium (summed over its legs)
# to be listed, so tiny trades on tiny chains don't flood the top of the list.
RELATIVE_MIN_PREMIUM = 250_000
# "vs Chain" at or above this is bolded gold: the day's unusual flow is at least
# as big as everything already open on that side of the chain.
RELATIVE_HIGHLIGHT_AT = 1.0

RELATIVE_COLUMNS = [
    {"name": "Ticker",  "id": "ticker"},
    {"name": "Side",    "id": "side"},
    {"name": "Legs",    "id": "legs", "type": "numeric"},
    {"name": "Volume",  "id": "volume", "type": "numeric",
     "format": Format(group=Group.yes)},
    {"name": "Premium", "id": "total_spent_fmt"},
    {"name": "Chain $", "id": "chain_prem_fmt"},
    # Easy to drop: delete this entry (and its width in app_theme.py).
    {"name": "vs Chain", "id": "vs_chain", "type": "numeric",
     "format": Format(scheme=Scheme.fixed, precision=1,
                      symbol=Symbol.yes, symbol_suffix="x")},
    # Hidden: the numbers behind the text columns, plus the biggest leg's
    # expiry for the preview highlight.
    {"name": "Expiry",  "id": "expiration_date"},
    {"name": "Premium (raw)", "id": "total_spent", "type": "numeric"},
    {"name": "Chain $ (raw)", "id": "chain_prem", "type": "numeric"},
]
RELATIVE_HIDDEN_COLUMNS = ["expiration_date", "total_spent", "chain_prem"]
RELATIVE_DEFAULT_SORT = [{"column_id": "vs_chain", "direction": "desc"}]


def get_unusual_data() -> pd.DataFrame:
    """
    Pull every unusual volume row, join spot price, compute vol/OI ratio and DTE.
    Sorted by total premium spent descending — no custom scoring needed.
    """
    try:
        db_path = get_latest_db()
    except FileNotFoundError as e:
        logger.warning(str(e))
        return pd.DataFrame()

    try:
        conn = sqlite3.connect(str(db_path))
        df = pd.read_sql_query(
            """
            SELECT
                u.ticker,
                u.expiration_date,
                u.side,
                u.strike,
                u.volume,
                u.openInterest,
                u.unusualness,
                u.total_spent,
                oc.spot_price
            FROM unusual_volume_report u
            LEFT JOIN option_chain oc
              ON u.ticker        = oc.ticker
             AND u.expiration_date = oc.expiration_date
            """,
            conn,
        )
        conn.close()
    except Exception as e:
        logger.error(f"Failed loading unusual data: {e}")
        return pd.DataFrame()

    if df.empty:
        return df

    # ── Types ────────────────────────────────────────────────────────────
    df["expiration_date"] = pd.to_datetime(df["expiration_date"], errors="coerce")
    df["total_spent"]     = pd.to_numeric(df["total_spent"],     errors="coerce").fillna(0)
    df["volume"]          = pd.to_numeric(df["volume"],          errors="coerce").fillna(0).astype(int)
    df["openInterest"]    = pd.to_numeric(df["openInterest"],    errors="coerce").fillna(0).astype(int)
    df["strike"]          = pd.to_numeric(df["strike"],          errors="coerce")
    df["spot_price"]      = pd.to_numeric(df["spot_price"],      errors="coerce")
    df["side"]            = df["side"].str.strip().str.upper()

    # ── DTE (calendar days) ──────────────────────────────────────────────
    today = pd.Timestamp.today().normalize()
    df["DTE"] = (df["expiration_date"] - today).dt.days.clip(lower=0)

    # ── Vol / OI ratio ───────────────────────────────────────────────────
    df["vol_oi"] = (
        df["volume"] / df["openInterest"].replace(0, float("nan"))
    ).round(1)

    # ── Strike distance from spot (%) ────────────────────────────────────
    df["strike_pct"] = (
        (df["strike"] / df["spot_price"].replace(0, float("nan")) - 1) * 100
    ).round(2)

    # ── Directional lean ──────────────────────────────────────────────────
    # OTM/ATM calls (strike at or above spot) need the stock to keep
    # climbing to pay off → bullish-leaning. OTM/ATM puts (strike at or
    # below spot) need the stock to keep falling → bearish-leaning. Deep
    # ITM legs behave more like stock replacement, so they're left blank
    # rather than force-tagged.
    df["lean"] = ""
    df.loc[(df["side"] == "CALL") & (df["strike_pct"] >= 0), "lean"] = "Bullish"
    df.loc[(df["side"] == "PUT") & (df["strike_pct"] <= 0), "lean"] = "Bearish"

    # ── Format after date math ───────────────────────────────────────────
    df["expiration_date"] = df["expiration_date"].dt.strftime("%Y-%m-%d")

    # Sort: biggest premium first
    df = df.sort_values("total_spent", ascending=False).reset_index(drop=True)

    return df


def get_chain_premium() -> pd.DataFrame:
    """
    Whole-chain open premium per ticker and side: option_chain's
    call_chain_oi_premium / put_chain_oi_premium (OI x lastPrice x 100 over
    every strike), summed across all expirations in the snapshot.

    Older snapshots without those columns fall back to the OTM-only totals,
    which are smaller, so ratios read higher there.

    Returns columns: ticker, side ("CALL"/"PUT"), chain_prem.
    """
    try:
        with sqlite3.connect(str(get_latest_db())) as conn:
            have = {r[1] for r in conn.execute("PRAGMA table_info(option_chain)")}
            if {"call_chain_oi_premium", "put_chain_oi_premium"} <= have:
                c_col, p_col = "call_chain_oi_premium", "put_chain_oi_premium"
            else:
                c_col, p_col = "otm_call_premium_total", "otm_put_premium_total"
                logger.warning("Snapshot has no chain_oi_premium columns; "
                               "Relative to Chain uses OTM premium totals instead.")
            df = pd.read_sql_query(
                f"SELECT ticker, SUM({c_col}) AS CALL, SUM({p_col}) AS PUT "
                f"FROM option_chain GROUP BY ticker",
                conn,
            )
    except Exception as e:
        logger.error(f"Failed loading chain premium: {e}")
        return pd.DataFrame(columns=["ticker", "side", "chain_prem"])

    df = df.melt(id_vars="ticker", var_name="side", value_name="chain_prem")
    df["chain_prem"] = pd.to_numeric(df["chain_prem"], errors="coerce")
    return df


def build_relative_view(rows: pd.DataFrame) -> pd.DataFrame:
    """
    Roll unusual contracts up to one row per ticker + side and score each
    against its own chain:

        vs_chain = summed unusual premium / whole-chain open premium (same side)

    So $3M of unusual calls on a ticker whose calls hold $600K in total reads
    5.0x and ranks above a bigger dollar print on a chain that dwarfs it.
    Ticker-sides under RELATIVE_MIN_PREMIUM are dropped. A chain with no
    premium on record gets a blank vs_chain and sorts last.
    """
    if rows.empty:
        return rows

    # Biggest leg per ticker-side: its expiry drives the preview highlight,
    # and it's described in the ticker tooltip.
    top = (rows.sort_values("total_spent", ascending=False)
               .drop_duplicates(["ticker", "side"])
               .set_index(["ticker", "side"]))

    agg = (rows.groupby(["ticker", "side"], as_index=False)
               .agg(total_spent=("total_spent", "sum"),
                    volume=("volume", "sum"),
                    legs=("total_spent", "size")))
    agg = agg[agg["total_spent"] >= RELATIVE_MIN_PREMIUM]
    if agg.empty:
        return agg

    keys = list(zip(agg["ticker"], agg["side"]))
    agg["expiration_date"] = [top.at[k, "expiration_date"] for k in keys]
    agg["top_leg"] = [
        f"Biggest leg: {top.at[k, 'expiration_date']} "
        f"${top.at[k, 'strike']:g} {k[1]}, {format_money_3sig(top.at[k, 'total_spent'])}"
        for k in keys
    ]

    agg = agg.merge(get_chain_premium(), on=["ticker", "side"], how="left")
    chain = agg["chain_prem"].where(agg["chain_prem"] > 0)
    agg["vs_chain"] = (agg["total_spent"] / chain).round(2)
    return agg.sort_values("vs_chain", ascending=False, na_position="last")


def _sort_rows(df: pd.DataFrame, sort_by) -> pd.DataFrame:
    """Header-click sorting (sort_action="custom", multi-column). Text money
    columns sort on the numbers behind them; Expiry is YYYY-MM-DD text, which
    sorts correctly as-is."""
    if not sort_by:
        return df
    cols, asc = [], []
    for s in sort_by:
        col = DISPLAY_TO_NUMERIC.get(s["column_id"], s["column_id"])
        if col in df.columns:
            cols.append(col)
            asc.append(s["direction"] == "asc")
    if not cols:
        return df
    return df.sort_values(cols, ascending=asc, kind="mergesort", na_position="last")


# ── Layout ────────────────────────────────────────────────────────────────────

def layout():
    return html.Div(
        [
            html.P(
                PAGE_CAPTION,
                id="uv-caption",
                style={"fontSize": px(Fonts.HINT), "fontStyle": "italic",
                       "textAlign": "center", "marginBottom": "8px",
                       "color": ThemeColors.TEXT_PRIMARY},
            ),

            # Controls row
            html.Div(
                [
                    dcc.Input(
                        id="uv-ticker-filter",
                        type="text",
                        placeholder="Filter ticker…",
                        debounce=True,
                        style={"width": "160px", "marginRight": "12px"},
                    ),
                    dcc.Store(id="uv-big-premium-active", data=False),
                    # Big Premium is a per-contract preset, so it only shows
                    # in the By Premium view.
                    html.Div(
                        html.Button(
                            BIG_PREMIUM_BTN_LABEL,
                            id="uv-big-premium-btn",
                            n_clicks=0,
                            style=BIG_PREMIUM_BTN_STYLE,
                        ),
                        id="uv-big-premium-wrap",
                    ),
                    dcc.RadioItems(
                        id="uv-view",
                        options=[
                            {"label": " By Premium", "value": VIEW_PREMIUM},
                            {"label": " Relative to Chain", "value": VIEW_RELATIVE},
                        ],
                        value=VIEW_PREMIUM,
                        inline=True,
                        inputStyle={"marginRight": "4px"},
                        labelStyle={"marginRight": "14px", "fontSize": px(Fonts.CONTROL),
                                    "color": ThemeColors.TEXT_PRIMARY, "cursor": "pointer"},
                    ),
                ],
                style={"display": "flex", "alignItems": "center", "marginBottom": "12px"},
            ),

            # Main content: table + preview
            html.Div(
                [
                    # ── Left: table ──────────────────────────────────────
                    html.Div(
                        [
                            dash_table.DataTable(
                                id="uv-table",
                                columns=PREMIUM_COLUMNS,
                                hidden_columns=HIDDEN_COLUMNS,
                                data=[],
                                page_size=25,
                                # DTE shows as a hover tooltip on the Expiry cell
                                tooltip_data=[],
                                tooltip_delay=0,
                                tooltip_duration=None,
                                # Sorted in the callback, so Premium sorts by
                                # value, not as text.
                                sort_action="custom",
                                sort_mode="multi",
                                sort_by=PREMIUM_DEFAULT_SORT,
                                style_table=UNUSUAL_STYLE_TABLE,
                                style_cell=UNUSUAL_STYLE_CELL,
                                style_cell_conditional=UNUSUAL_STYLE_CELL_CONDITIONAL,
                                page_current=0,
                                style_header=UNUSUAL_STYLE_HEADER,
                                style_data_conditional=UNUSUAL_STYLE_DATA_CONDITIONAL + [
                                    # Side colours
                                    {
                                        "if": {"filter_query": '{side} = "CALL"', "column_id": "side"},
                                        "color": ThemeColors.BULL_TEXT,
                                        "fontWeight": "bold",
                                    },
                                    {
                                        "if": {"filter_query": '{side} = "PUT"', "column_id": "side"},
                                        "color": ThemeColors.BEAR_TEXT,
                                        "fontWeight": "bold",
                                    },
                                    # Relative view: flow at least as big as the open chain
                                    {
                                        "if": {"filter_query": f"{{vs_chain}} >= {RELATIVE_HIGHLIGHT_AT}",
                                               "column_id": "vs_chain"},
                                        "color": ThemeColors.HIGHLIGHT,
                                        "fontWeight": "bold",
                                    },
                                ],
                            )
                        ],
                        className="panel",
                        # Fixed share, so a wide table can't push the preview off the page
                        style={"flex": f"0 0 {UNUSUAL_TABLE_SHARE}", "minWidth": "0",
                               "paddingRight": "20px"},
                    ),

                    # ── Right: chain preview ─────────────────────────────
                    html.Div(
                        [
                            html.H3("Ticker Preview", style={"textAlign": "center"}),
                            dcc.Graph(
                                id="uv-preview-graph",
                                figure=fit_to_container(placeholder_fig("Click a row to preview the chain")),
                                config={"displayModeBar": False},
                                # Width fills the panel; height stays the usual chart height.
                                style={"width": "100%", "height": px(GRAPH_HEIGHT)},
                            ),
                        ],
                        className="panel",
                        style={"flex": "1 1 0", "minWidth": "0", "paddingLeft": "20px"},
                    ),
                ],
                style={"display": "flex", "alignItems": "flex-start"},
            ),
        ],
        style={"padding": "20px"},
    )


# ── Callbacks ─────────────────────────────────────────────────────────────────

@dash.callback(
    Output("uv-big-premium-active", "data"),
    Output("uv-big-premium-btn", "style"),
    Output("uv-big-premium-btn", "children"),
    Input("uv-big-premium-btn", "n_clicks"),
    State("uv-big-premium-active", "data"),
    prevent_initial_call=True,
)
def toggle_big_premium(n_clicks, is_active):
    new_state = not is_active
    style = BIG_PREMIUM_BTN_ACTIVE_STYLE if new_state else BIG_PREMIUM_BTN_STYLE
    label = BIG_PREMIUM_BTN_LABEL_ACTIVE if new_state else BIG_PREMIUM_BTN_LABEL
    return new_state, style, label


@dash.callback(
    Output("uv-table", "data"),
    Output("uv-table", "tooltip_data"),
    Output("uv-table", "columns"),
    Output("uv-table", "hidden_columns"),
    Output("uv-table", "style_cell_conditional"),
    Output("uv-table", "sort_by"),
    Output("uv-table", "page_current"),
    Output("uv-caption", "children"),
    Output("uv-big-premium-wrap", "style"),
    Input("uv-ticker-filter", "value"),
    Input("uv-big-premium-active", "data"),
    Input("uv-table", "sort_by"),
    Input("uv-view", "value"),
)
def update_table(ticker_filter, big_premium_active, sort_by, view):
    relative = (view == VIEW_RELATIVE)

    # Switching views swaps the column set and resets sort + page. Any other
    # trigger leaves the table's shape alone.
    if dash.callback_context.triggered_id == "uv-view":
        sort_by = RELATIVE_DEFAULT_SORT if relative else PREMIUM_DEFAULT_SORT
        shape = (
            RELATIVE_COLUMNS if relative else PREMIUM_COLUMNS,
            RELATIVE_HIDDEN_COLUMNS if relative else HIDDEN_COLUMNS,
            UNUSUAL_RELATIVE_CELL_CONDITIONAL if relative else UNUSUAL_STYLE_CELL_CONDITIONAL,
            sort_by,
            0,
            RELATIVE_CAPTION if relative else PAGE_CAPTION,
            {"display": "none"} if relative else {},
        )
    else:
        shape = (dash.no_update,) * 7

    df = get_unusual_data()
    if df.empty:
        return ([], []) + shape

    # Ticker search (both views)
    if ticker_filter:
        term = ticker_filter.strip().upper()
        df = df[df["ticker"].str.upper().str.contains(term, na=False)]

    if relative:
        df = _sort_rows(build_relative_view(df), sort_by)
        if df.empty:
            return ([], []) + shape
        df = df.assign(total_spent_fmt=df["total_spent"].map(format_money_3sig),
                       chain_prem_fmt=df["chain_prem"].map(format_money_3sig))
        tooltips = [{"ticker": t} for t in df["top_leg"]]
        return (df.to_dict("records"), tooltips) + shape

    # Big Premium preset: $800K+ spent, 30+ days to expiration (By Premium only)
    if big_premium_active:
        df = df[
            (df["total_spent"] > BIG_PREMIUM_MIN_SPENT)
            & (df["DTE"] >= BIG_PREMIUM_MIN_DTE)
        ]

    df = _sort_rows(df, sort_by)
    df = df.assign(total_spent_fmt=df["total_spent"].map(format_money_3sig))
    tooltips = [{"expiration_date": f"{int(d)} DTE" if pd.notna(d) else ""}
                for d in df["DTE"]]
    return (df.to_dict("records"), tooltips) + shape


@dash.callback(
    Output("uv-preview-graph", "figure"),
    Input("uv-table", "active_cell"),
    State("uv-table", "derived_viewport_data"),
    prevent_initial_call=True,
)
def preview_chain(active_cell, rows):
    # derived_viewport_data is the current page *after* sorting/filtering,
    # so active_cell["row"] indexes straight into it.
    if not active_cell or not rows:
        return fit_to_container(placeholder_fig("Click a row to preview the chain"))

    idx = active_cell["row"]
    if idx < 0 or idx >= len(rows):
        return fit_to_container(placeholder_fig("Click a row to preview the chain"))

    row    = rows[idx]
    symbol = row.get("ticker")
    expiry = row.get("expiration_date")

    if not symbol:
        return fit_to_container(placeholder_fig("Click a row to preview the chain"))

    try:
        return fit_to_container(make_option_chain_figure(
            symbol=symbol,
            show_unusual=True,
            highlight_expiry=expiry,
            view_mode="premium",
        ))
    except Exception:
        return fit_to_container(placeholder_fig(f"Error loading {symbol}"))