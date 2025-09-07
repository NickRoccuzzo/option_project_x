# File: option_project_x/scripts/utils.py
import sqlite3
import json
import re
import numpy as np
import pandas as pd
import yfinance as yf
import plotly.graph_objects as go
from option_project_x.themes.app_theme import ThemeColors, finalize_fig, build_option_chain_layout, BASE_LAYOUT
from pathlib import Path
from html import escape

# Path to your SQLite DB
SQLITE_DB_PATH = 'options.db'

# cache for symbol -> full_name
_FULLNAME_CACHE: dict[str, str] = {}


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


def get_option_data(symbol):
    """
    Load the main option‐chain rows for a given symbol.
    """
    conn = sqlite3.connect(SQLITE_DB_PATH)
    query = '''
    SELECT
      expiration_date,
      call_strike_OI,
      call_volume_OI,
      call_OI_OI,
      put_strike_OI,
      put_volume_OI,
      put_OI_OI,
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
    Load up to all the unusual volume annotations for a given ticker.
    """
    conn = sqlite3.connect(SQLITE_DB_PATH)
    query = '''
    SELECT expiration_date, side, strike, volume
    FROM unusual_volume_report
    WHERE ticker = ?
    '''
    df = pd.read_sql_query(query, conn, params=[symbol])
    conn.close()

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


# Enhanced version of make_option_chain_figure with expiration date highlighting
# Add this enhanced function to your option_project_x/scripts/utils.py

def make_option_chain_figure(symbol: str, show_unusual: bool = False, highlight_expiry: str = None) -> go.Figure:
    """
    Build and return the Plotly Figure for a given ticker,
    optionally overlaying up to 5 unusual‐volume annotations.

    Args:
        symbol: Stock ticker symbol
        show_unusual: Whether to show unusual volume annotations
        highlight_expiry: Expiration date to highlight (YYYY-MM-DD format)
    """
    symbol = symbol.strip().upper()
    if not symbol or symbol not in get_tickers():
        return go.Figure()

    # Robust last/prev and daily change
    last_price, prev_close, chg_abs, chg_pct = get_last_price_and_change(symbol)

    # Load data
    df = get_option_data(symbol)
    if df.empty:
        # still give a nice titled, themed empty figure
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

    # Build traces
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

    # HIGHLIGHT EXPIRATION DATE - Add this before the last price line
    # HIGHLIGHT EXPIRATION DATE - Subtle version
    if highlight_idx is not None:
        # Add subtle vertical line at the highlighted expiration
        fig.add_vline(
            x=highlight_idx,
            line=dict(
                color='rgba(138, 43, 226, 0.8)',  # Purple with transparency
                width=3,  # Slightly thicker for shadow effect
                dash='dash'  # Dashed line
            ),
            annotation_text=f"🔮 {highlight_expiry}",  # Crystal ball emoji for mystical feel
            annotation_position="top",
            annotation_font_color='#8A2BE2',  # BlueViolet
            annotation_font_size=11,
            annotation_bgcolor='rgba(75, 0, 130, 0.15)',  # Indigo background with transparency
            annotation_bordercolor='#8A2BE2',
            annotation_borderwidth=2
        )

        # Add subtle highlighted background region for this expiry with shadow effect
        fig.add_vrect(
            x0=highlight_idx - 0.5,
            x1=highlight_idx + 0.5,
            fillcolor="rgba(138, 43, 226, 0.08)",  # Very subtle purple background
            layer="below",
            line_width=0,
        )

        # Enhance the markers at the highlighted expiry with purple diamonds
        if highlight_idx < len(df):
            call_strike = df.iloc[highlight_idx]['call_strike_OI']
            put_strike = df.iloc[highlight_idx]['put_strike_OI']

            # Add shadow effect with larger, more transparent markers behind
            fig.add_trace(
                go.Scatter(
                    x=[highlight_idx],
                    y=[call_strike],
                    mode='markers',
                    showlegend=False,
                    marker=dict(
                        size=28,  # Larger for shadow effect
                        symbol='diamond',
                        color='rgba(75, 0, 130, 0.3)',  # Semi-transparent indigo shadow
                        line=dict(width=1, color='rgba(75, 0, 130, 0.5)')
                    ),
                    hoverinfo='skip'  # Don't show hover for shadow
                )
            )

            fig.add_trace(
                go.Scatter(
                    x=[highlight_idx],
                    y=[put_strike],
                    mode='markers',
                    showlegend=False,
                    marker=dict(
                        size=28,  # Larger for shadow effect
                        symbol='diamond',
                        color='rgba(75, 0, 130, 0.3)',  # Semi-transparent indigo shadow
                        line=dict(width=1, color='rgba(75, 0, 130, 0.5)')
                    ),
                    hoverinfo='skip'  # Don't show hover for shadow
                )
            )

            # Add main purple diamond markers on top
            fig.add_trace(
                go.Scatter(
                    x=[highlight_idx],
                    y=[call_strike],
                    mode='markers',
                    showlegend=False,
                    marker=dict(
                        size=20,
                        symbol='diamond',
                        color='#8A2BE2',  # BlueViolet
                        line=dict(width=3, color='#4B0082')  # Indigo border
                    ),
                    hovertemplate=f'🔮 HIGHLIGHTED CALL<br>Strike: ${call_strike:.2f}<br>Expiry: {highlight_expiry}<extra></extra>'
                )
            )

            fig.add_trace(
                go.Scatter(
                    x=[highlight_idx],
                    y=[put_strike],
                    mode='markers',
                    showlegend=False,
                    marker=dict(
                        size=20,
                        symbol='diamond',
                        color='#8A2BE2',  # BlueViolet
                        line=dict(width=3, color='#4B0082')  # Indigo border
                    ),
                    hovertemplate=f'🔮 HIGHLIGHTED PUT<br>Strike: ${put_strike:.2f}<br>Expiry: {highlight_expiry}<extra></extra>'
                )
            )

    # Last price line + daily % change label (green/red)
    if last_price is not None:
        if chg_pct is not None:
            label = f"Last: ${last_price:,.2f} ({chg_pct:+.2f}%)"
            ann_color = (
                ThemeColors.POSITIVE_COLOR if (chg_abs is not None and chg_abs >= 0)
                else ThemeColors.NEGATIVE_COLOR
            )
        else:
            label = f"Last: ${last_price:,.2f}"
            ann_color = ThemeColors.TEXT_PRIMARY

        fig.add_hline(
            y=last_price,
            line=dict(color=ThemeColors.CURRENT_PRICE_LINE_COLOR, dash='dash'),
            annotation_text=f"Last Price: ${last_price:.2f}",
            annotation_position='top right',
            annotation_font_color=ThemeColors.TEXT_PRIMARY
        )

    # Unusual volume annotations
    if show_unusual:
        uv = get_unusual_volume(symbol)
        pos_map = {lbl: i for i, lbl in enumerate(labels)}
        count = 0
        for _, row in uv.iterrows():
            if count >= 5:
                break
            key = row['expiration_date'].strftime('%Y-%m-%d')
            if key in pos_map:
                is_call = row['side'].lower() == 'call'
                ay = -30 if is_call else 30
                border = ThemeColors.LINE_CALL_COLOR if is_call else ThemeColors.LINE_PUT_COLOR
                fig.add_annotation(
                    x=pos_map[key], y=row['strike'],
                    text=f"${row['strike']} {row['side'].title()} x{row['volume']}",
                    showarrow=True, arrowhead=2, ax=0, ay=ay,
                    bgcolor=ThemeColors.ANNOTATION_BG,
                    bordercolor=border, borderwidth=2,
                    font=dict(size=ThemeColors.ANNOTATION_FONT_SIZE, color=ThemeColors.TEXT_ON_DARK)
                )
                count += 1

        # Highlight the annotated points
        for _, row in uv.iterrows():
            key = row['expiration_date'].strftime('%Y-%m-%d')
            if key in pos_map:
                pos = pos_map[key]
                fig.add_trace(
                    go.Scatter(
                        x=[pos], y=[row['strike']], mode='markers', showlegend=False,
                        marker=dict(
                            size=20, symbol='circle',
                            color=ThemeColors.POSITIVE_COLOR if row['side'].lower() == 'call'
                            else ThemeColors.NEGATIVE_COLOR,
                            line=dict(width=2, color=ThemeColors.TEXT_ON_DARK)
                        ),
                        hovertemplate='Strike: $%{y:.2f}<br>Date: ' + key +
                                      '<br>Vol: ' + str(row['volume']) + '<extra></extra>'
                    )
                )

    # ALWAYS apply the theme layout & return
    full_name = get_full_name(symbol)
    fig.update_layout(**build_option_chain_layout(
        symbol=symbol,
        full_name=full_name,
        last_price=last_price,
        idx=list(idx),
        labels=labels
    ))

    # Build colored % span for the title
    safe_name = escape(full_name)

    # tweak these if you want different sizes
    TICKER_SIZE_PX = 22
    NAME_SIZE_PX = 14

    ticker_html = f"<span style='font-weight:800; font-size:{TICKER_SIZE_PX}px'>{symbol}</span>"
    name_html = f"<span style='font-style:italic; font-size:{NAME_SIZE_PX}px'>{safe_name}</span>"

    # colored % span (green/red/gray)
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

    # compose final title - add expiry info if highlighted
    title_parts = [f"{ticker_html} | {name_html}"]
    if price_html:
        title_parts.append(price_html)
    if highlight_expiry:
        title_parts.append(f"<span style='color:gold'>📅 {highlight_expiry}</span>")

    title_html = " | ".join(title_parts)

    # keep your existing title styling, just swap the text
    current_title = (fig.layout.title.to_plotly_json() if fig.layout.title else {})
    fig.update_layout(title={**current_title, "text": title_html})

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
        title    = c.get("title", "—")
        provider = c.get("provider", {}).get("displayName", "Unknown")
        pubDate  = c.get("pubDate")
        date     = (
            pd.to_datetime(pubDate)
              .strftime("%b %d, %Y %I:%M %p")
            if pubDate else "Unknown date"
        )
        summary  = c.get("summary") or c.get("description", "")
        # robust link extraction
        link = ""
        click = c.get("clickThroughUrl")
        if isinstance(click, dict):
            link = click.get("url", "")
        if not link:
            link = c.get("previewUrl") or c.get("canonicalUrl", {}).get("url", "")

        out.append({
            "title":    title,
            "provider": provider,
            "date":     date,
            "summary":  summary,
            "link":     link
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
        df["Start Date"] = pd.to_datetime(df["Start Date"])\
                              .dt.strftime("%Y-%m-%d")

    return df


def get_institutional_holders(symbol: str) -> pd.DataFrame:
    """
    Return the top institutional holders for `symbol`,
    or an empty DF with the expected columns if none are available.
    Formats Value as a human‑readable dollar amount.
    """
    cols = ["Report Date","Holder","Pct Held","Shares","Value","Pct Change"]
    try:
        raw = yf.Ticker(symbol).get_institutional_holders().copy()
    except Exception:
        return pd.DataFrame([], columns=cols)

    # if they didn't give us a Date Reported, bail
    if "Date Reported" not in raw.columns:
        return pd.DataFrame([], columns=cols)

    df = raw.rename(columns={
        "Date Reported": "Report Date",
        "pctHeld":       "Pct Held",
        "pctChange":     "Pct Change"
    }).copy()

    # already string‑formatted date, but just in case:
    df["Report Date"] = pd.to_datetime(df["Report Date"])\
                            .dt.strftime("%Y-%m-%d")

    # format money & pct/number columns
    df["Value"]      = df["Value"].astype(int).map("${:,}".format)
    df["Shares"]     = df["Shares"].astype(int).map("{:,}".format)
    df["Pct Held"]   = (df["Pct Held"] * 100).map("{:,.2f}%".format)
    df["Pct Change"] = (df["Pct Change"] * 100).map("{:+.2f}%".format)

    return df

def strip_html(raw: str) -> str:
    if not raw:
        return ""
    # remove any <tag>…</tag> or self‑closing <tag/>
    return re.sub(r"<[^>]*>", "", raw)

