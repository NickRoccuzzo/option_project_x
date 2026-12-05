# File: option_project_x/scripts/utils.py
import sqlite3
import json
import logging
import math
import numpy as np
import pandas as pd
import yfinance as yf
import plotly.graph_objects as go
from option_project_x.themes.app_theme import (
    ThemeColors, Fonts, finalize_fig, build_option_chain_layout, BASE_LAYOUT,
    marker_sizes, top_premium_marker_colors,
)
from option_project_x.scripts.db_utils import get_latest_db
from pathlib import Path
from html import escape

logger = logging.getLogger(__name__)

# cache for symbol -> full_name
_FULLNAME_CACHE: dict[str, str] = {}


def replace_zeros_with_none(series: pd.Series) -> pd.Series:
    """Replace zero values with None so Plotly skips them in line plots."""
    return series.replace(0, None)


def format_volume_compact(value: int) -> str:
    """Format volume/OI as compact string: 1.2K, 45K, 2.1M"""
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M".replace('.0M', 'M')
    elif value >= 1_000:
        return f"{value / 1_000:.1f}K".replace('.0K', 'K')
    else:
        return str(value)


def format_money_3sig(value) -> str:
    """
    Compact dollars for tables, cut (not rounded) to 3 significant digits:
    13,458,119 -> $13.4M, 1,345,789,000 -> $1.34B, 250,000 -> $250K, 999 -> $999.
    Trailing zeros are dropped ($13.0M -> $13M). Used by the Nodes and
    Unusual Volume tables.
    """
    try:
        v = float(value)
    except (TypeError, ValueError):
        return ""
    if math.isnan(v):
        return ""
    sign, a = ("-" if v < 0 else ""), abs(v)
    for div, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= div:
            x = a / div                              # 1 <= x < 1000
            decimals = 3 - len(str(int(x)))          # keep 3 significant digits
            x = math.floor(x * 10 ** decimals + 1e-9) / 10 ** decimals
            text = f"{x:.{decimals}f}".rstrip("0").rstrip(".") if decimals else f"{x:.0f}"
            return f"{sign}${text}{suffix}"
    return f"{sign}${a:,.0f}"


def format_money_compact(value: float) -> str:
    """Format money as compact string: $1.2M, $45K, $832"""
    if value >= 1_000_000:
        return f"${value / 1_000_000:.1f}M".replace('.0M', 'M')
    elif value >= 1_000:
        return f"${value / 1_000:.1f}K".replace('.0K', 'K')
    else:
        return f"${int(value)}"


def get_full_name(symbol: str) -> str:
    """Return the human-friendly name for a ticker (fallback to the symbol)."""
    sym = symbol.upper()
    if sym in _FULLNAME_CACHE:
        return _FULLNAME_CACHE[sym]

    tickers_path = Path("tickers.json")  # adjust if your file lives elsewhere
    if tickers_path.exists():
        raw = json.loads(tickers_path.read_text())
        for sector, inds in raw.items():
            for industry, arr in inds.items():
                for t in arr:
                    _FULLNAME_CACHE[t["symbol"].upper()] = t["full_name"]

    return _FULLNAME_CACHE.get(sym, sym)


def get_tickers():
    """Return a list of all distinct tickers in the option_chain table."""
    conn = sqlite3.connect(str(get_latest_db()))
    df = pd.read_sql_query(
        "SELECT DISTINCT ticker FROM option_chain ORDER BY ticker",
        conn
    )
    conn.close()
    return df['ticker'].tolist()


def get_option_data(symbol):
    """Load the main option chain rows for a given symbol."""
    conn = sqlite3.connect(str(get_latest_db()))
    query = '''
        SELECT
          expiration_date,
          call_strike_OI,
          call_volume_OI,
          call_OI_OI,
          call_premium_OI,
          call_contractSymbol_OI,

          call_strike_OI_2nd,
          call_OI_OI_2nd,
          call_premium_OI_2nd,
          call_contractSymbol_OI_2nd,

          put_strike_OI,
          put_volume_OI,
          put_OI_OI,
          put_premium_OI,
          put_contractSymbol_OI,

          put_strike_OI_2nd,
          put_OI_OI_2nd,
          put_premium_OI_2nd,
          put_contractSymbol_OI_2nd,

          call_OI_sum,
          put_OI_sum
        FROM option_chain
        WHERE ticker = ?
        ORDER BY expiration_date
    '''
    df = pd.read_sql_query(query, conn, params=[symbol.upper()])
    conn.close()

    df['expiration_date'] = pd.to_datetime(df['expiration_date'], errors='coerce')
    df = df.dropna(subset=['expiration_date'])
    df['expiration_date'] = df['expiration_date'].dt.normalize()

    return df


def _finite(val):
    """
    Coerce to float, or None when the value is missing OR not finite.
 
    NaN and inf are treated as absent so everything downstream can rely on a
    plain `is not None` check. This is the guard whose absence produced the
    "+nan%" render.
    """
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if np.isfinite(f) else None
 
 
def get_last_price_and_change(symbol: str):
    """
    Returns (last_price, previous_close, change_abs, change_pct).
 
    last and prev are always drawn from the same frame as adjacent sessions,
    so the percentage cannot collapse into a spurious 0.00%. Every returned
    value is either a finite float or None.
    """
    symbol = (symbol or "").upper().strip()
    tkr = yf.Ticker(symbol)
    last = prev = None
 
    # ── PRIMARY: matched pair out of fast_info ───────────────────────────────
    # `lastPrice` and `regularMarketPreviousClose` are iloc[-1] and iloc[-2]
    # of the same internal frame. Both keys are camelCase because that is what
    # FastInfo.keys() contains in yfinance 1.7 — snake_case variants silently
    # return None.
    try:
        fi = getattr(tkr, "fast_info", None)
        if fi is not None:
            lp = _finite(fi.get("lastPrice"))
            pc = _finite(fi.get("regularMarketPreviousClose"))
            if lp is not None and pc is not None:
                last, prev = lp, pc
    except Exception as e:
        logger.debug(f"fast_info unavailable for {symbol}: {e}")
 
    # ── FALLBACK: matched pair out of one history call ───────────────────────
    # Only runs if the primary did not yield BOTH values, so the two sources
    # are never mixed. auto_adjust=False mirrors what fast_info uses, and 10d
    # survives a long weekend plus a holiday.
    if last is None or prev is None:
        try:
            hist = tkr.history(period="10d", interval="1d", auto_adjust=False)
            if hist is not None and not hist.empty and "Close" in hist:
                closes = hist["Close"].dropna()
                if len(closes) >= 2:
                    last = _finite(closes.iloc[-1])
                    prev = _finite(closes.iloc[-2])
                elif len(closes) == 1:
                    # One bar only: a price, but nothing to compare it to.
                    last = _finite(closes.iloc[-1])
                    prev = None
        except Exception as e:
            logger.warning(f"history() fallback failed for {symbol}: {e}")
 
    # ── Change ───────────────────────────────────────────────────────────────
    change_abs = change_pct = None
    if last is not None and prev is not None and prev != 0:
        change_abs = last - prev
        raw_pct = (change_abs / prev) * 100.0
        # Snap tiny float residue (e.g. 0.0049%) to 0.00%
        if abs(raw_pct) < 0.005:
            raw_pct = 0.0
        change_pct = round(raw_pct, 2)
        if not np.isfinite(change_abs) or not np.isfinite(change_pct):
            change_abs = change_pct = None
 
    return last, prev, change_abs, change_pct


def get_option_chain_summary(symbol: str) -> dict:
    """
    Calculate total volume and premium spent across all expirations for a ticker.
    Returns dict with call_volume_total, put_volume_total, call_spent_total, put_spent_total, top_volume_contracts.
    """
    try:
        ticker = yf.Ticker(symbol)
        expirations = ticker.options

        if not expirations:
            return {
                'call_volume_total': 0,
                'put_volume_total': 0,
                'call_spent_total': 0,
                'put_spent_total': 0,
                'top_volume_contracts': []
            }
    except Exception:
        return {
            'call_volume_total': 0,
            'put_volume_total': 0,
            'call_spent_total': 0,
            'put_spent_total': 0,
            'top_volume_contracts': []
        }

    call_volume_total = 0
    put_volume_total = 0
    call_spent_total = 0
    put_spent_total = 0
    all_contracts = []

    for exp in expirations:
        try:
            chain = ticker.option_chain(exp)
            if chain is None or chain.calls is None or chain.puts is None:
                continue

            calls = chain.calls.copy()
            puts = chain.puts.copy()

            # Fill NaN values
            calls[['volume', 'lastPrice', 'strike']] = calls[['volume', 'lastPrice', 'strike']].fillna(0)
            puts[['volume', 'lastPrice', 'strike']] = puts[['volume', 'lastPrice', 'strike']].fillna(0)

            # Sum volumes
            call_volume_total += int(calls['volume'].sum())
            put_volume_total += int(puts['volume'].sum())

            # Calculate total spent (volume * lastPrice * 100 per contract)
            calls['spent'] = calls['volume'] * calls['lastPrice'] * 100
            puts['spent'] = puts['volume'] * puts['lastPrice'] * 100

            call_spent_total += int(calls['spent'].sum())
            put_spent_total += int(puts['spent'].sum())

            # Collect all contracts for top volume tracking
            for _, row in calls.iterrows():
                if row['volume'] > 0:
                    all_contracts.append({
                        'expiration': exp,
                        'side': 'CALL',
                        'strike': float(row['strike']),
                        'volume': int(row['volume']),
                        'spent': int(row['spent'])
                    })

            for _, row in puts.iterrows():
                if row['volume'] > 0:
                    all_contracts.append({
                        'expiration': exp,
                        'side': 'PUT',
                        'strike': float(row['strike']),
                        'volume': int(row['volume']),
                        'spent': int(row['spent'])
                    })

        except Exception as e:
            logger.warning(f"Error processing {exp} for summary: {e}")
            continue

    # Get top 3 by volume
    all_contracts.sort(key=lambda x: x['volume'], reverse=True)
    top_3 = all_contracts[:3]

    return {
        'call_volume_total': call_volume_total,
        'put_volume_total': put_volume_total,
        'call_spent_total': call_spent_total,
        'put_spent_total': put_spent_total,
        'top_volume_contracts': top_3
    }


def make_option_chain_figure(
        symbol: str,
        show_unusual: bool = False,  # Deprecated parameter, kept for compatibility
        highlight_expiry: str | None = None,
        highlight_structure: str | None = None,
        view_mode='oi'
) -> go.Figure:
    """
    Build and return the Plotly Figure for a given ticker.
    Now shows only top 3 contracts by volume with special highlighting for #1.
    """
    symbol = (symbol or "").strip().upper()
    if not symbol or symbol not in get_tickers():
        return go.Figure()

    # Robust last/prev and daily change
    last_price, prev_close, chg_abs, chg_pct = get_last_price_and_change(symbol)

    # Load data
    df = get_option_data(symbol)
    if df.empty:
        fig = go.Figure()
        labels, idx = [], []
        full_name = get_full_name(symbol)
        fig.update_layout(**build_option_chain_layout(
            symbol=symbol, full_name=full_name, last_price=None, idx=idx, labels=labels
        ))
        finalize_fig(fig)
        return fig

    labels = df['expiration_date'].dt.strftime('%Y-%m-%d').tolist()
    idx = np.arange(len(df))

    # Find highlighted expiry index if provided
    highlight_idx = None
    if highlight_expiry:
        try:
            highlight_idx = labels.index(highlight_expiry)
        except ValueError:
            pass

    # Replace zeros with None for cleaner line plots
    df['call_strike_OI'] = replace_zeros_with_none(df['call_strike_OI'])
    df['put_strike_OI'] = replace_zeros_with_none(df['put_strike_OI'])
    df['call_strike_OI_2nd'] = replace_zeros_with_none(df['call_strike_OI_2nd'])
    df['put_strike_OI_2nd'] = replace_zeros_with_none(df['put_strike_OI_2nd'])

    if view_mode == 'premium':
        # Use premium for sizing in Premium View
        call_data_1st = df['call_premium_OI']
        call_data_2nd = df['call_premium_OI_2nd']
        put_data_1st = df['put_premium_OI']
        put_data_2nd = df['put_premium_OI_2nd']
    else:
        # Use OI for sizing in Open Interest View (default)
        call_data_1st = df['call_OI_OI']
        call_data_2nd = df['call_OI_OI_2nd']
        put_data_1st = df['put_OI_OI']
        put_data_2nd = df['put_OI_OI_2nd']

    # CHANGED — the local `_pair_sizes()` helper that used to sit here was
    # called twice (primary, then secondary) with separate peaks, so the two
    # series were normalized on independent scales and their marker sizes were
    # not comparable. Replaced by one shared normalization across all four
    # series. See app_theme.marker_sizes() for the full explanation.
    call_sizes, put_sizes, call_sizes_2nd, put_sizes_2nd = marker_sizes(
        call_data_1st, put_data_1st,
        call_data_2nd, put_data_2nd,
    )

    # Largest-$-premium call (gold) and put (purple), across both ranks.
    # Everything else keeps the normal translucent fill + call/put border.
    call_fill, call_line, call_fill_2nd, call_line_2nd = top_premium_marker_colors(
        df['call_premium_OI'], df['call_premium_OI_2nd'],
        df['call_strike_OI'], df['call_strike_OI_2nd'],
        fill=ThemeColors.CALL_MARKER_TRANSPARENT, line=ThemeColors.LINE_CALL_COLOR,
        top_fill=ThemeColors.TOP_CALL_PREMIUM_FILL, top_line=ThemeColors.TOP_CALL_PREMIUM_COLOR,
    )
    put_fill, put_line, put_fill_2nd, put_line_2nd = top_premium_marker_colors(
        df['put_premium_OI'], df['put_premium_OI_2nd'],
        df['put_strike_OI'], df['put_strike_OI_2nd'],
        fill=ThemeColors.PUT_MARKER_TRANSPARENT, line=ThemeColors.LINE_PUT_COLOR,
        top_fill=ThemeColors.TOP_PUT_PREMIUM_FILL, top_line=ThemeColors.TOP_PUT_PREMIUM_COLOR,
    )

    # Build traces with PRIMARY markers (connectgaps=True skips None values)
    fig = go.Figure([
        go.Scatter(
            x=idx, y=df['call_strike_OI'], mode='markers+lines', name='Call Strike',
            line=dict(color=ThemeColors.LINE_CALL_COLOR, width=1.7),
            marker=dict(
                size=call_sizes,
                symbol=ThemeColors.MARKER_CALL_SYMBOL,
                sizemode='area',
                color=call_fill,
                line=dict(width=2.2, color=call_line)
            ),
            customdata=df[['call_volume_OI', 'call_OI_OI', 'call_contractSymbol_OI']].to_numpy(),
            hovertemplate=(
                    'CALL $%{y:.2f}<br>'
                    'Vol: %{customdata[0]}<br>'
                    'OI: %{customdata[1]}<br>'
                    'Premium: ' + df['call_premium_OI'].apply(lambda x: format_money_compact(x)) +
                    '<extra></extra>'
            ),
            connectgaps=True
        ),
        go.Scatter(
            x=idx, y=df['put_strike_OI'], mode='markers+lines', name='Put Strike',
            line=dict(color=ThemeColors.LINE_PUT_COLOR, width=1.7),
            marker=dict(
                size=put_sizes,
                symbol=ThemeColors.MARKER_PUT_SYMBOL,
                sizemode='area',
                color=put_fill,
                line=dict(width=2.2, color=put_line)
            ),
            customdata=df[['put_volume_OI', 'put_OI_OI', 'put_contractSymbol_OI']].to_numpy(),
            hovertemplate=(
                    'PUT $%{y:.2f}<br>'
                    'Vol: %{customdata[0]}<br>'
                    'OI: %{customdata[1]}<br>'
                    'Premium: ' + df['put_premium_OI'].apply(lambda x: format_money_compact(x)) +
                    '<extra></extra>'
            ),
            connectgaps=True
        ),
        go.Bar(
            x=idx, y=df['call_OI_sum'], name='Call OI Sum', yaxis='y2', opacity=0.45,
            marker_color=ThemeColors.BAR_CALL_COLOR, hovertemplate='%{y}<extra></extra>'
        ),
        go.Bar(
            x=idx, y=df['put_OI_sum'], name='Put OI Sum', yaxis='y2', opacity=0.45,
            marker_color=ThemeColors.BAR_PUT_COLOR, hovertemplate='%{y}<extra></extra>'
        )
    ])

    # Add 2nd largest OI with SMALLER MARKERS + lines
    fig.add_trace(
        go.Scatter(
            x=idx, y=df['call_strike_OI_2nd'],
            mode='markers+lines',
            name='Call Strike (2nd)',
            line=dict(color=ThemeColors.LINE_CALL_COLOR, width=1.2, dash='dot'),
            marker=dict(
                size=call_sizes_2nd,
                symbol=ThemeColors.MARKER_CALL_SYMBOL,
                sizemode='area',
                color=call_fill_2nd,
                line=dict(width=1.5, color=call_line_2nd)
            ),
            opacity=0.5,
            customdata=df[['call_OI_OI_2nd', 'call_contractSymbol_OI_2nd']].to_numpy(),
            hovertemplate=(
                    '2nd CALL $%{y:.2f}<br>'
                    'OI: %{customdata[0]}<br>'
                    'Premium: ' + df['call_premium_OI_2nd'].apply(
                lambda x: format_money_compact(x)
            ) +
                    '<extra></extra>'
            ),

            connectgaps=True
        )
    )
    fig.add_trace(
        go.Scatter(
            x=idx, y=df['put_strike_OI_2nd'],
            mode='markers+lines',
            name='Put Strike (2nd)',
            line=dict(color=ThemeColors.LINE_PUT_COLOR, width=1.2, dash='dot'),
            marker=dict(
                size=put_sizes_2nd,
                symbol=ThemeColors.MARKER_PUT_SYMBOL,
                sizemode='area',
                color=put_fill_2nd,
                line=dict(width=1.5, color=put_line_2nd)
            ),
            opacity=0.5,
            customdata=df[['put_OI_OI_2nd', 'put_contractSymbol_OI_2nd']].to_numpy(),
            hovertemplate=(
                    '2nd PUT $%{y:.2f}<br>'
                    'OI: %{customdata[0]}<br>'
                    'Premium: ' + df['put_premium_OI_2nd'].apply(
                lambda x: format_money_compact(x)
            ) +
                    '<extra></extra>'
            ),
            connectgaps=True
        )
    )
    # HIGHLIGHT EXPIRATION DATE - subtle colored band only (no icons/symbols)
    if highlight_idx is not None:
        structure = (highlight_structure or "").strip().upper()
        shade = {
            "BULLISH": ThemeColors.STRUCTURE_BULL_SHADE,
            "BEARISH": ThemeColors.STRUCTURE_BEAR_SHADE,
        }.get(structure, ThemeColors.STRUCTURE_NEUTRAL_SHADE)

        fig.add_vrect(
            x0=highlight_idx - 0.5,
            x1=highlight_idx + 0.5,
            fillcolor=shade,
            layer="below",
            line_width=0
        )

    # Last price line
    if last_price is not None:
        fig.add_hline(
            y=last_price,
            line=dict(color=ThemeColors.CURRENT_PRICE_LINE_COLOR, dash='dash'),
            annotation_text=f"Last Price: ${last_price:.2f}",
            annotation_position='top right',
            annotation_font_color=ThemeColors.TEXT_PRIMARY
        )

    # NEW UNIFIED ANNOTATION SYSTEM - Top 3 volume contracts only
    summary = get_option_chain_summary(symbol)
    top_contracts = summary.get('top_volume_contracts', [])

    if top_contracts:
        pos_map = {lbl: i for i, lbl in enumerate(labels)}

        for rank, contract in enumerate(top_contracts[:3], start=1):
            exp_key = contract['expiration']
            if exp_key not in pos_map:
                continue

            pos = pos_map[exp_key]
            strike = contract['strike']
            side = contract['side']
            volume = contract['volume']
            spent = contract['spent']

            is_call = side == 'CALL'
            vol_fmt = format_volume_compact(volume)
            spent_fmt = format_money_compact(spent)

            # Multi-line annotation text
            annotation_text = (
                f"${strike:.0f} {side}<br>"
                f"Vol: {vol_fmt}<br>"
                f"{spent_fmt}"
            )

            # Position: calls above, puts below
            ay = -45 if is_call else 45

            # Border color matches call/put
            border_color = ThemeColors.LINE_CALL_COLOR if is_call else ThemeColors.LINE_PUT_COLOR

            # Special light blue background for #1 ranked contract
            if rank == 1:
                bg_color = ThemeColors.CALLOUT_TOP_BG  # Light blue
                border_width = 3.0
                font_size = Fonts.CALLOUT_TOP
            else:
                bg_color = ThemeColors.ANNOTATION_BG
                border_width = 2.5
                font_size = Fonts.CALLOUT

            fig.add_annotation(
                x=pos,
                y=strike,
                text=annotation_text,
                showarrow=True,
                arrowhead=2,
                arrowsize=1,
                arrowwidth=2,
                ax=0,
                ay=ay,
                bgcolor=bg_color,
                bordercolor=border_color,
                borderwidth=border_width,
                borderpad=6,
                font=dict(
                    size=font_size,
                    color=ThemeColors.TEXT_ON_DARK,
                    family=Fonts.ANNOTATION
                ),
                align="center",
                opacity=0.95
            )

            # Emphasize the point with a marker
            marker_size = 24 if rank == 1 else 20
            marker_opacity = 1.0 if rank == 1 else 0.85

            fig.add_trace(
                go.Scatter(
                    x=[pos],
                    y=[strike],
                    mode='markers',
                    showlegend=False,
                    marker=dict(
                        size=marker_size,
                        symbol='circle',
                        color=ThemeColors.POSITIVE_COLOR if is_call else ThemeColors.NEGATIVE_COLOR,
                        line=dict(width=3, color=ThemeColors.TEXT_ON_DARK),
                        opacity=marker_opacity
                    ),
                    hovertemplate=(
                        f"<b>TOP #{rank} VOLUME</b><br>"
                        f"Strike: ${strike:.2f}<br>"
                        f"Vol: {vol_fmt}<br>"
                        f"Spent: {spent_fmt}<extra></extra>"
                    )
                )
            )

    # Layout & title
    full_name = get_full_name(symbol)
    fig.update_layout(**build_option_chain_layout(
        symbol=symbol,
        full_name=full_name,
        last_price=last_price,
        idx=list(idx),
        labels=labels
    ))

    # Build title: TICKER | Name | $price (pct), same as the live chart
    safe_name = escape(full_name)
    TICKER_SIZE_PX = Fonts.CHART_TICKER
    NAME_SIZE_PX = Fonts.CHART_NAME

    ticker_html = f"<span style='font-weight:800; font-size:{TICKER_SIZE_PX}px'>{symbol}</span>"
    name_html = f"<span style='font-style:italic; font-size:{NAME_SIZE_PX}px'>{safe_name}</span>"

    price_html = ""
    if last_price is not None:
        price_html = f"${last_price:,.2f}"
        if chg_pct is not None:
            if chg_pct > 0:
                pct_color = ThemeColors.POSITIVE_COLOR
            elif chg_pct < 0:
                pct_color = ThemeColors.NEGATIVE_COLOR
            else:
                pct_color = ThemeColors.TEXT_PRIMARY
            pct_html = f"<span style='color:{pct_color}'>{chg_pct:+.2f}%</span>"
            price_html = f"{price_html} ({pct_html})"

    title_parts = [f"{ticker_html} | {name_html}"]
    if price_html:
        title_parts.append(price_html)

    if highlight_expiry:
        title_parts.append(f"Expiry: {highlight_expiry}")

    title_html = " | ".join(title_parts)

    current_title = (fig.layout.title.to_plotly_json() if fig.layout.title else {})
    fig.update_layout(title={**current_title, "text": title_html})

    finalize_fig(fig)
    return fig