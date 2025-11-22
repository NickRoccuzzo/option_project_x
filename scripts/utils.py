# File: option_project_x/scripts/utils.py
import sqlite3
import json
import re
import logging
import numpy as np
import pandas as pd
import yfinance as yf
import plotly.graph_objects as go
from option_project_x.themes.app_theme import ThemeColors, finalize_fig, build_option_chain_layout, BASE_LAYOUT
from pathlib import Path
from html import escape

logger = logging.getLogger(__name__)


# Path to your SQLite DB
SQLITE_DB_PATH = 'options.db'

# cache for symbol -> full_name
_FULLNAME_CACHE: dict[str, str] = {}


def format_volume_compact(value: int) -> str:
    """Format volume/OI as compact string: 1.2K, 45K, 2.1M"""
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M".replace('.0M', 'M')
    elif value >= 1_000:
        return f"{value / 1_000:.1f}K".replace('.0K', 'K')
    else:
        return str(value)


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
    """
    Return a list of all distinct tickers in the option_chain table.
    """
    conn = sqlite3.connect(SQLITE_DB_PATH)
    df = pd.read_sql_query(
        "SELECT DISTINCT ticker FROM option_chain ORDER BY ticker",
        conn
    )
    conn.close()
    return df['ticker'].tolist()


def get_top_plays_rank(symbol: str) -> tuple[int | None, int | None]:
    """
    Get the Top Plays rank for a given symbol.
    Returns (rank_numeric, total_count) or (None, None) if not found.
    """
    if not symbol:
        return None, None

    conn = sqlite3.connect(SQLITE_DB_PATH)
    try:
        # Get the symbol's final_score
        score_query = """
        SELECT final_score 
        FROM market_structure_report 
        WHERE ticker = ? 
        LIMIT 1
        """
        score_result = pd.read_sql_query(score_query, conn, params=[symbol.upper()])

        if score_result.empty:
            return None, None

        symbol_score = score_result['final_score'].iloc[0]

        # Get total count and rank based on final_score
        rank_query = """
        SELECT 
            COUNT(*) as total_count,
            SUM(CASE WHEN final_score > ? THEN 1 ELSE 0 END) + 1 as rank_numeric
        FROM market_structure_report
        """
        rank_result = pd.read_sql_query(rank_query, conn, params=[symbol_score])

        if rank_result.empty:
            return None, None

        rank_numeric = int(rank_result['rank_numeric'].iloc[0])
        total_count = int(rank_result['total_count'].iloc[0])

        return rank_numeric, total_count

    except Exception:
        return None, None
    finally:
        conn.close()


def get_option_data(symbol):
    """
    Load the main option chain rows for a given symbol.
    """
    conn = sqlite3.connect(SQLITE_DB_PATH)
    query = '''
    SELECT
      expiration_date,
      call_strike_OI,
      call_volume_OI,
      call_OI_OI,
      call_strike_OI_2nd,
      call_OI_OI_2nd,
      call_strike_OI_3rd,
      call_OI_OI_3rd,
      put_strike_OI,
      put_volume_OI,
      put_OI_OI,
      put_strike_OI_2nd,
      put_OI_OI_2nd,
      put_strike_OI_3rd,
      put_OI_OI_3rd,
      call_OI_sum,
      put_OI_sum
    FROM option_chain
    WHERE ticker = ?
    ORDER BY expiration_date
    '''
    df = pd.read_sql_query(query, conn, params=[symbol])
    conn.close()

    df['expiration_date'] = pd.to_datetime(df['expiration_date']).dt.normalize()
    return df


def get_unusual_volume(symbol):
    """
    Load unusual volume data for a given ticker from database.
    """
    conn = sqlite3.connect(SQLITE_DB_PATH)
    query = '''
    SELECT expiration_date, side, strike, volume, openInterest, total_spent
    FROM unusual_volume_report
    WHERE ticker = ?
    '''
    df = pd.read_sql_query(query, conn, params=[symbol])
    conn.close()

    if df.empty:
        return df

    df['expiration_date'] = pd.to_datetime(df['expiration_date']).dt.normalize()
    return df


def get_last_price_and_change(symbol: str):
    """
    Returns (last_price, previous_close, change_abs, change_pct).
    Prefers regular-market pair; falls back to history; snaps micro moves to 0.00%.
    """
    symbol = (symbol or "").upper().strip()
    tkr = yf.Ticker(symbol)
    last = prev = None

    # Prefer REGULAR market pair first for consistency
    try:
        fi = getattr(tkr, "fast_info", {}) or {}
        last = next((float(fi[k]) for k in (
            "regular_market_price", "regularMarketPrice", "last_price"
        ) if fi.get(k) is not None), last)
        prev = next((float(fi[k]) for k in (
            "regular_market_previous_close", "regularMarketPreviousClose", "previous_close", "previousClose"
        ) if fi.get(k) is not None), prev)
    except Exception:
        pass

    # Fallback to recent history if needed
    try:
        if last is None or prev is None:
            hist = tkr.history(period="5d")
            closes = hist.get("Close")
            if closes is not None:
                closes = closes.dropna()
                if last is None and len(closes) >= 1:
                    last = float(closes.iloc[-1])
                if prev is None and len(closes) >= 2:
                    prev = float(closes.iloc[-2])
    except Exception:
        pass

    change_abs = change_pct = None
    if last is not None and prev is not None and prev != 0:
        change_abs = last - prev
        raw_pct = (change_abs / prev) * 100.0
        # Snap tiny float residue (e.g., 0.0049%) to 0.00%
        if abs(raw_pct) < 0.005:
            raw_pct = 0.0
        change_pct = round(raw_pct, 2)

    return last, prev, change_abs, change_pct


def get_option_chain_summary(symbol: str) -> dict:
    """
    Calculate total volume and premium spent across all expirations for a ticker.
    Returns dict with call_volume_total, put_volume_total, call_spent_total, put_spent_total.
    """
    # We need to query yfinance directly to get lastPrice for all contracts
    # since the DB doesn't store individual contract premiums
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
    all_contracts = []  # For finding top 3 by volume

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


# ─── make_option_chain_figure (structure-colored highlight) ───────────────────
def make_option_chain_figure(
        symbol: str,
        show_unusual: bool = False,
        highlight_expiry: str | None = None,  # YYYY-MM-DD
        highlight_structure: str | None = None  # "BULLISH" | "BEARISH" | None
) -> go.Figure:
    """
    Build and return the Plotly Figure for a given ticker with inline unusual volume annotations.
    """
    symbol = (symbol or "").strip().upper()
    if not symbol or symbol not in get_tickers():
        return go.Figure()

    # Robust last/prev and daily change
    last_price, prev_close, chg_abs, chg_pct = get_last_price_and_change(symbol)

    # Get Top Plays rank
    rank_numeric, total_count = get_top_plays_rank(symbol)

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
            pass  # Date not found in labels

    # Normalize for marker sizing
    all_oi = np.concatenate([df['call_OI_OI'], df['put_OI_OI']])
    if all_oi.size:
        mi, ma = all_oi.min(), all_oi.max()
        norm = np.ones_like(all_oi) if ma == mi else (all_oi - mi) / (ma - mi)
        half = len(df)
        call_norm, put_norm = norm[:half], norm[half:]
    else:
        call_norm = put_norm = np.zeros(len(df))

    call_sizes = ThemeColors.SIZE_FLOOR + call_norm * (ThemeColors.SIZE_PEAK - ThemeColors.SIZE_FLOOR)
    put_sizes = ThemeColors.SIZE_FLOOR + put_norm * (ThemeColors.SIZE_PEAK - ThemeColors.SIZE_FLOOR)

    # Normalize for SECONDARY marker sizing (2nd largest OI)
    all_oi_2nd = np.concatenate([df['call_OI_OI_2nd'], df['put_OI_OI_2nd']])
    if all_oi_2nd.size and all_oi_2nd.max() > 0:
        mi2, ma2 = all_oi_2nd.min(), all_oi_2nd.max()
        norm2 = np.ones_like(all_oi_2nd) if ma2 == mi2 else (all_oi_2nd - mi2) / (ma2 - mi2)
        half = len(df)
        call_norm_2nd, put_norm_2nd = norm2[:half], norm2[half:]
    else:
        call_norm_2nd = put_norm_2nd = np.zeros(len(df))

    call_sizes_2nd = ThemeColors.SIZE_FLOOR_2ND + call_norm_2nd * (
                ThemeColors.SIZE_PEAK_2ND - ThemeColors.SIZE_FLOOR_2ND)
    put_sizes_2nd = ThemeColors.SIZE_FLOOR_2ND + put_norm_2nd * (ThemeColors.SIZE_PEAK_2ND - ThemeColors.SIZE_FLOOR_2ND)

    # Normalize for TERTIARY marker sizing (3rd largest OI)
    all_oi_3rd = np.concatenate([df['call_OI_OI_3rd'], df['put_OI_OI_3rd']])
    if all_oi_3rd.size and all_oi_3rd.max() > 0:
        mi3, ma3 = all_oi_3rd.min(), all_oi_3rd.max()
        norm3 = np.ones_like(all_oi_3rd) if ma3 == mi3 else (all_oi_3rd - mi3) / (ma3 - mi3)
        half = len(df)
        call_norm_3rd, put_norm_3rd = norm3[:half], norm3[half:]
    else:
        call_norm_3rd = put_norm_3rd = np.zeros(len(df))

    call_sizes_3rd = ThemeColors.SIZE_FLOOR_3RD + call_norm_3rd * (
                ThemeColors.SIZE_PEAK_3RD - ThemeColors.SIZE_FLOOR_3RD)
    put_sizes_3rd = ThemeColors.SIZE_FLOOR_3RD + put_norm_3rd * (ThemeColors.SIZE_PEAK_3RD - ThemeColors.SIZE_FLOOR_3RD)

    # Build traces with PRIMARY markers
    fig = go.Figure([
        go.Scatter(
            x=idx, y=df['call_strike_OI'], mode='markers+lines', name='Call Strike',
            line=dict(color=ThemeColors.LINE_CALL_COLOR, width=1.7),
            marker=dict(
                size=call_sizes,
                symbol=ThemeColors.MARKER_CALL_SYMBOL,
                sizemode='area',
                color=ThemeColors.CALL_MARKER_TRANSPARENT,
                line=dict(width=2.2, color=ThemeColors.LINE_CALL_COLOR)
            ),
            customdata=np.stack([df['call_volume_OI'], df['call_OI_OI']], axis=-1),
            hovertemplate='CALL $%{y:.2f}<br>Vol: %{customdata[0]}<br>OI: %{customdata[1]}<extra></extra>'
        ),
        go.Scatter(
            x=idx, y=df['put_strike_OI'], mode='markers+lines', name='Put Strike',
            line=dict(color=ThemeColors.LINE_PUT_COLOR, width=1.7),
            marker=dict(
                size=put_sizes,
                symbol=ThemeColors.MARKER_PUT_SYMBOL,
                sizemode='area',
                color=ThemeColors.PUT_MARKER_TRANSPARENT,
                line=dict(width=2.2, color=ThemeColors.LINE_PUT_COLOR)
            ),
            customdata=np.stack([df['put_volume_OI'], df['put_OI_OI']], axis=-1),
            hovertemplate='PUT $%{y:.2f}<br>Vol: %{customdata[0]}<br>OI: %{customdata[1]}<extra></extra>'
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
                color=ThemeColors.CALL_MARKER_TRANSPARENT,
                line=dict(width=1.5, color=ThemeColors.LINE_CALL_COLOR)
            ),
            opacity=0.5,
            hovertemplate='2nd CALL $%{y:.2f}<br>OI: ' + df['call_OI_OI_2nd'].astype(str) + '<extra></extra>'
        )
    )
    fig.add_trace(
        go.Scatter(
            x=idx, y=df['call_strike_OI_3rd'],
            mode='markers+lines',
            name='Call Strike (3rd)',
            line=dict(color=ThemeColors.LINE_CALL_COLOR, width=1.0, dash='dash'),
            marker=dict(
                size=call_sizes_3rd,
                symbol=ThemeColors.MARKER_CALL_SYMBOL,
                sizemode='area',
                color=ThemeColors.CALL_MARKER_TRANSPARENT,
                line=dict(width=1.0, color=ThemeColors.LINE_CALL_COLOR)
            ),
            opacity=0.3,
            hovertemplate='3rd CALL $%{y:.2f}<br>OI: ' + df['call_OI_OI_3rd'].astype(str) + '<extra></extra>'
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
                color=ThemeColors.PUT_MARKER_TRANSPARENT,
                line=dict(width=1.5, color=ThemeColors.LINE_PUT_COLOR)
            ),
            opacity=0.5,
            hovertemplate='2nd PUT $%{y:.2f}<br>OI: ' + df['put_OI_OI_2nd'].astype(str) + '<extra></extra>'
        )
    )
    fig.add_trace(
        go.Scatter(
            x=idx, y=df['put_strike_OI_3rd'],
            mode='markers+lines',
            name='Put Strike (3rd)',
            line=dict(color=ThemeColors.LINE_PUT_COLOR, width=1.0, dash='dash'),
            marker=dict(
                size=put_sizes_3rd,
                symbol=ThemeColors.MARKER_PUT_SYMBOL,
                sizemode='area',
                color=ThemeColors.PUT_MARKER_TRANSPARENT,
                line=dict(width=1.0, color=ThemeColors.LINE_PUT_COLOR)
            ),
            opacity=0.3,
            hovertemplate='3rd PUT $%{y:.2f}<br>OI: ' + df['put_OI_OI_3rd'].astype(str) + '<extra></extra>'
        )
    )

    # HIGHLIGHT EXPIRATION DATE – subtle colored band only (no icons/symbols)
    if highlight_idx is not None:
        # Determine shade by structure (fallback to gentle purple)
        structure = (highlight_structure or "").strip().upper()
        shade = {
            "BULLISH": "rgba(50, 168, 82, 0.16)",  # green ~16% opacity
            "BEARISH": "rgba(222, 53, 87, 0.16)",  # red   ~16% opacity
        }.get(structure, "rgba(138, 43, 226, 0.12)")  # fallback subtle purple

        fig.add_vrect(
            x0=highlight_idx - 0.5,
            x1=highlight_idx + 0.5,
            fillcolor=shade,
            layer="below",
            line_width=0
        )

    # Last price line + daily % change label (green/red)
    if last_price is not None:
        fig.add_hline(
            y=last_price,
            line=dict(color=ThemeColors.CURRENT_PRICE_LINE_COLOR, dash='dash'),
            annotation_text=f"Last Price: ${last_price:.2f}",
            annotation_position='top right',
            annotation_font_color=ThemeColors.TEXT_PRIMARY
        )

    # Unusual volume annotations (inline on chart)
    if show_unusual:
        uv = get_unusual_volume(symbol)
        if not uv.empty:
            pos_map = {lbl: i for i, lbl in enumerate(labels)}

            for _, row in uv.iterrows():
                key = row['expiration_date'].strftime('%Y-%m-%d')
                if key not in pos_map:
                    continue

                is_call = row['side'].lower() == 'call'
                pos = pos_map[key]

                # Format values compactly
                vol_fmt = format_volume_compact(int(row['volume']))
                oi_fmt = format_volume_compact(int(row['openInterest']))
                spent_fmt = format_money_compact(float(row['total_spent']))

                # Build multi-line annotation text
                strike_line = f"${row['strike']:.0f} {row['side'].upper()}"
                qty_line = f"Qty: {vol_fmt} / OI: {oi_fmt}"
                spent_line = spent_fmt

                annotation_text = f"{strike_line}<br>{qty_line}<br>{spent_line}"

                # Position: calls above, puts below
                ay = -40 if is_call else 40
                border_color = ThemeColors.LINE_CALL_COLOR if is_call else ThemeColors.LINE_PUT_COLOR

                fig.add_annotation(
                    x=pos,
                    y=row['strike'],
                    text=annotation_text,
                    showarrow=True,
                    arrowhead=2,
                    arrowsize=1,
                    arrowwidth=2,
                    ax=0,
                    ay=ay,
                    bgcolor=ThemeColors.ANNOTATION_BG,
                    bordercolor=border_color,
                    borderwidth=2.5,
                    borderpad=6,
                    font=dict(
                        size=10,
                        color=ThemeColors.TEXT_ON_DARK,
                        family="Arial, sans-serif"
                    ),
                    align="center",
                    opacity=0.95
                )

                # Highlight the point on the chart
                fig.add_trace(
                    go.Scatter(
                        x=[pos],
                        y=[row['strike']],
                        mode='markers',
                        showlegend=False,
                        marker=dict(
                            size=22,
                            symbol='circle',
                            color=ThemeColors.POSITIVE_COLOR if is_call else ThemeColors.NEGATIVE_COLOR,
                            line=dict(width=3, color=ThemeColors.TEXT_ON_DARK),
                            opacity=0.9
                        ),
                        hovertemplate=f'<b>UNUSUAL VOLUME</b><br>Strike: ${row["strike"]:.2f}<br>Volume: {vol_fmt}<br>OI: {oi_fmt}<br>Spent: {spent_fmt}<extra></extra>'
                    )
                )

    # Layout & title with Top Plays integration
    full_name = get_full_name(symbol)
    fig.update_layout(**build_option_chain_layout(
        symbol=symbol,
        full_name=full_name,
        last_price=last_price,
        idx=list(idx),
        labels=labels
    ))

    # Build enhanced title with Top Plays rank
    safe_name = escape(full_name)
    TICKER_SIZE_PX = 22
    NAME_SIZE_PX = 14

    ticker_html = f"<span style='font-weight:800; font-size:{TICKER_SIZE_PX}px'>{symbol}</span>"
    name_html = f"<span style='font-style:italic; font-size:{NAME_SIZE_PX}px'>{safe_name}</span>"

    price_html = ""
    if last_price is not None:
        price_html = f"${last_price:,.2f}"
        # Include colored % change if available
        if chg_pct is not None:
            if chg_pct > 0:
                pct_color = ThemeColors.POSITIVE_COLOR
            elif chg_pct < 0:
                pct_color = ThemeColors.NEGATIVE_COLOR
            else:
                pct_color = ThemeColors.TEXT_PRIMARY
            pct_html = f"<span style='color:{pct_color}'>{chg_pct:+.2f}%</span>"
            price_html = f"{price_html} ({pct_html})"

    # Compose final title with Top Plays rank integration
    title_parts = [f"{ticker_html} | {name_html}"]
    if price_html:
        title_parts.append(price_html)

    # Add Top Plays rank if available
    if rank_numeric is not None and total_count is not None:
        rank_color = ThemeColors.POSITIVE_COLOR if rank_numeric <= 50 else ThemeColors.TEXT_PRIMARY
        rank_html = f"<span style='color:{rank_color}'>Top Plays Rank: #{rank_numeric}/{total_count}</span>"
        title_parts.append(rank_html)

    if highlight_expiry:
        title_parts.append(f"Expiry: {highlight_expiry}")

    title_html = " | ".join(title_parts)

    current_title = (fig.layout.title.to_plotly_json() if fig.layout.title else {})
    fig.update_layout(title={**current_title, "text": title_html})

    # Add summary info box and top volume annotations
    summary = get_option_chain_summary(symbol)

    call_vol_fmt = format_volume_compact(summary['call_volume_total'])
    put_vol_fmt = format_volume_compact(summary['put_volume_total'])
    call_spent_fmt = format_money_compact(summary['call_spent_total'])
    put_spent_fmt = format_money_compact(summary['put_spent_total'])

    info_box_text = (
        f"<b>Chain Summary</b><br>"
        f"<span style='color:{ThemeColors.POSITIVE_COLOR}'>Call</span> / "
        f"<span style='color:{ThemeColors.NEGATIVE_COLOR}'>Put</span> Volume<br>"
        f"<span style='color:{ThemeColors.POSITIVE_COLOR}'>{call_vol_fmt}</span> / "
        f"<span style='color:{ThemeColors.NEGATIVE_COLOR}'>{put_vol_fmt}</span><br>"
        f"<span style='color:{ThemeColors.POSITIVE_COLOR}'>Call</span> / "
        f"<span style='color:{ThemeColors.NEGATIVE_COLOR}'>Put</span> Premium<br>"
        f"<span style='color:{ThemeColors.POSITIVE_COLOR}'>{call_spent_fmt}</span> / "
        f"<span style='color:{ThemeColors.NEGATIVE_COLOR}'>{put_spent_fmt}</span>"
    )

    fig.add_annotation(
        text=info_box_text,
        xref="paper", yref="paper",
        x=0.98, y=0.98,
        xanchor="right", yanchor="top",
        showarrow=False,
        bgcolor=ThemeColors.ANNOTATION_BG,
        bordercolor="#666",
        borderwidth=2,
        borderpad=8,
        font=dict(
            size=10,
            color=ThemeColors.TEXT_ON_DARK,
            family=ThemeColors.FONT_FAMILY
        ),
        align="left",
        opacity=0.92
    )

    # Add top 3 volume contract annotations (small, compact)
    pos_map = {lbl: i for i, lbl in enumerate(labels)}
    for i, contract in enumerate(summary['top_volume_contracts']):
        exp_key = contract['expiration']
        if exp_key not in pos_map:
            continue

        pos = pos_map[exp_key]
        strike = contract['strike']
        side = contract['side']
        volume = contract['volume']

        is_call = side == 'CALL'
        vol_fmt = format_volume_compact(volume)

        # Compact annotation: "$135 CALL x36K"
        annotation_text = f"${strike:.0f} {side} x{vol_fmt}"

        # Position slightly offset from the strike line
        # Calls slightly above, puts slightly below
        ay = -25 if is_call else 25
        border_color = ThemeColors.LINE_CALL_COLOR if is_call else ThemeColors.LINE_PUT_COLOR

        fig.add_annotation(
            x=pos,
            y=strike,
            text=annotation_text,
            showarrow=True,
            arrowhead=1,
            arrowsize=0.8,
            arrowwidth=1.5,
            ax=0,
            ay=ay,
            bgcolor=ThemeColors.ANNOTATION_BG,
            bordercolor=border_color,
            borderwidth=1.5,
            borderpad=3,
            font=dict(
                size=8,
                color=ThemeColors.TEXT_ON_DARK,
                family=ThemeColors.FONT_FAMILY
            ),
            align="center",
            opacity=0.85
        )

    finalize_fig(fig)
    return fig


def get_top_news(symbol: str) -> list[dict]:
    """Return up to 10 news items for `symbol`."""
    ticker = yf.Ticker(symbol)
    try:
        raw = ticker.get_news(count=10, tab="news") or []
    except Exception:
        raw = []

    out = []
    for art in raw[:10]:
        c = art.get("content", {})
        title = c.get("title", "—")
        provider = c.get("provider", {}).get("displayName", "Unknown")
        pubDate = c.get("pubDate")
        date = (
            pd.to_datetime(pubDate)
            .strftime("%b %d, %Y %I:%M %p")
            if pubDate else "Unknown date"
        )
        summary = c.get("summary") or c.get("description", "")
        # robust link extraction
        link = ""
        click = c.get("clickThroughUrl")
        if isinstance(click, dict):
            link = click.get("url", "")
        if not link:
            link = c.get("previewUrl") or c.get("canonicalUrl", {}).get("url", "")

        out.append({
            "title": title,
            "provider": provider,
            "date": date,
            "summary": summary,
            "link": link
        })
    return out


def get_insider_transactions(symbol: str) -> pd.DataFrame:
    """
    Return the latest insider transactions for `symbol`,
    or an empty DF with the expected columns if none are available.
    Drops the URL column, formats Value and Start Date.
    """
    cols = [
        "Shares", "Value", "URL Text", "Insider",
        "Position", "Transaction", "Start Date", "Ownership"
    ]

    # 1) Fetch or return an empty frame
    try:
        df = yf.Ticker(symbol).get_insider_transactions().copy()
    except Exception:
        return pd.DataFrame([], columns=cols)

    # 2) If no rows, bail
    if df.empty:
        return pd.DataFrame([], columns=cols)

    # 3) Drop the URL column
    df = df.drop(columns=["URL Text"], errors="ignore")

    # 4) Format the Value column as $x,xxx (skip NaNs)
    if "Value" in df.columns:
        df["Value"] = df["Value"].apply(
            lambda x: f"${int(x):,}" if pd.notna(x) else ""
        )

    # 5) Strip off the time from Start Date
    if "Start Date" in df.columns:
        df["Start Date"] = pd.to_datetime(df["Start Date"]) \
            .dt.strftime("%Y-%m-%d")

    return df


def get_institutional_holders(symbol: str) -> pd.DataFrame:
    """
    Return the top institutional holders for `symbol`,
    or an empty DF with the expected columns if none are available.
    Formats Value as a human-readable dollar amount.
    """
    cols = ["Report Date", "Holder", "Pct Held", "Shares", "Value", "Pct Change"]
    try:
        raw = yf.Ticker(symbol).get_institutional_holders().copy()
    except Exception:
        return pd.DataFrame([], columns=cols)

    # if they didn't give us a Date Reported, bail
    if "Date Reported" not in raw.columns:
        return pd.DataFrame([], columns=cols)

    df = raw.rename(columns={
        "Date Reported": "Report Date",
        "pctHeld": "Pct Held",
        "pctChange": "Pct Change"
    }).copy()

    # already string-formatted date, but just in case:
    df["Report Date"] = pd.to_datetime(df["Report Date"]) \
        .dt.strftime("%Y-%m-%d")

    # format money & pct/number columns
    df["Value"] = df["Value"].astype(int).map("${:,}".format)
    df["Shares"] = df["Shares"].astype(int).map("{:,}".format)
    df["Pct Held"] = (df["Pct Held"] * 100).map("{:,.2f}%".format)
    df["Pct Change"] = (df["Pct Change"] * 100).map("{:+.2f}%".format)

    return df


def strip_html(raw: str) -> str:
    if not raw:
        return ""
    # remove any <tag>…</tag> or self-closing <tag/>
    return re.sub(r"<[^>]*>", "", raw)