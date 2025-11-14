# File: option_project_x/scripts/live_query.py
"""
Live querying module for fetching option chain data directly from yfinance.
Designed to work seamlessly with existing visualization functions.
"""

import logging
import numpy as np
import pandas as pd
import yfinance as yf
from typing import Optional, Tuple, List

logger = logging.getLogger(__name__)


def safe_divide(n: float, d: float) -> float:
    """Safe division helper to avoid divide-by-zero errors."""
    if n is None or d is None or d == 0 or np.isnan(n) or np.isnan(d):
        return 0.0
    return n / d


def get_live_option_data(symbol: str) -> Tuple[Optional[pd.DataFrame], Optional[str]]:
    """
    Fetch live option chain data for a given ticker.

    Returns:
        (DataFrame, error_message) where DataFrame has columns matching SQLite schema:
        - expiration_date
        - call_strike_OI, call_volume_OI, call_OI_OI
        - put_strike_OI, put_volume_OI, put_OI_OI
        - call_OI_sum, put_OI_sum

        If error occurs, returns (None, error_message)
    """
    symbol = symbol.strip().upper()

    try:
        ticker = yf.Ticker(symbol)
        expirations = ticker.options

        if not expirations:
            return None, f"No options available for {symbol}"

    except Exception as e:
        logger.error(f"Failed to fetch options for {symbol}: {e}")
        return None, f"Error fetching data: {str(e)}"

    # Process each expiration
    rows = []
    for exp in expirations:
        try:
            chain = ticker.option_chain(exp)
            if chain is None or chain.calls is None or chain.puts is None:
                continue

            calls = chain.calls.copy()
            puts = chain.puts.copy()

            # Sanitize data
            calls[['volume', 'openInterest']] = calls[['volume', 'openInterest']].fillna(0)
            puts[['volume', 'openInterest']] = puts[['volume', 'openInterest']].fillna(0)

            # Get top 3 OI contracts
            call_OI = calls[calls.openInterest > 0]
            put_OI = puts[puts.openInterest > 0]

            # Calls - top 3
            if not call_OI.empty:
                calls_sorted = call_OI.sort_values('openInterest', ascending=False)
                call_strike_OI = float(calls_sorted.iloc[0].strike)
                call_volume_OI = int(calls_sorted.iloc[0].volume)
                call_OI_OI = int(calls_sorted.iloc[0].openInterest)

                call_strike_OI_2nd = float(calls_sorted.iloc[1].strike) if len(calls_sorted) > 1 else 0.0
                call_OI_OI_2nd = int(calls_sorted.iloc[1].openInterest) if len(calls_sorted) > 1 else 0

                call_strike_OI_3rd = float(calls_sorted.iloc[2].strike) if len(calls_sorted) > 2 else 0.0
                call_OI_OI_3rd = int(calls_sorted.iloc[2].openInterest) if len(calls_sorted) > 2 else 0
            else:
                call_strike_OI = call_strike_OI_2nd = call_strike_OI_3rd = 0.0
                call_volume_OI = call_OI_OI = call_OI_OI_2nd = call_OI_OI_3rd = 0

            # Puts - top 3
            if not put_OI.empty:
                puts_sorted = put_OI.sort_values('openInterest', ascending=False)
                put_strike_OI = float(puts_sorted.iloc[0].strike)
                put_volume_OI = int(puts_sorted.iloc[0].volume)
                put_OI_OI = int(puts_sorted.iloc[0].openInterest)

                put_strike_OI_2nd = float(puts_sorted.iloc[1].strike) if len(puts_sorted) > 1 else 0.0
                put_OI_OI_2nd = int(puts_sorted.iloc[1].openInterest) if len(puts_sorted) > 1 else 0

                put_strike_OI_3rd = float(puts_sorted.iloc[2].strike) if len(puts_sorted) > 2 else 0.0
                put_OI_OI_3rd = int(puts_sorted.iloc[2].openInterest) if len(puts_sorted) > 2 else 0
            else:
                put_strike_OI = put_strike_OI_2nd = put_strike_OI_3rd = 0.0
                put_volume_OI = put_OI_OI = put_OI_OI_2nd = put_OI_OI_3rd = 0

            # Get OI sums
            call_OI_sum = int(calls.openInterest.sum())
            put_OI_sum = int(puts.openInterest.sum())

            rows.append({
                'expiration_date': exp,
                'call_strike_OI': call_strike_OI,
                'call_volume_OI': call_volume_OI,
                'call_OI_OI': call_OI_OI,
                'call_strike_OI_2nd': call_strike_OI_2nd,
                'call_OI_OI_2nd': call_OI_OI_2nd,
                'call_strike_OI_3rd': call_strike_OI_3rd,
                'call_OI_OI_3rd': call_OI_OI_3rd,
                'put_strike_OI': put_strike_OI,
                'put_volume_OI': put_volume_OI,
                'put_OI_OI': put_OI_OI,
                'put_strike_OI_2nd': put_strike_OI_2nd,
                'put_OI_OI_2nd': put_OI_OI_2nd,
                'put_strike_OI_3rd': put_strike_OI_3rd,
                'put_OI_OI_3rd': put_OI_OI_3rd,
                'call_OI_sum': call_OI_sum,
                'put_OI_sum': put_OI_sum,
            })

        except Exception as e:
            logger.warning(f"Skipping {exp} for {symbol}: {e}")
            continue

    if not rows:
        return None, f"No valid option data found for {symbol}"

    df = pd.DataFrame(rows)
    df['expiration_date'] = pd.to_datetime(df['expiration_date']).dt.normalize()

    return df, None


def get_live_unusual_volume(symbol: str) -> Tuple[Optional[pd.DataFrame], Optional[str]]:
    """
    Compute unusual volume data live for a given ticker.

    Returns DataFrame with columns:
    - expiration_date, side, strike, volume, openInterest
    """
    symbol = symbol.strip().upper()

    try:
        ticker = yf.Ticker(symbol)
        expirations = ticker.options

        if not expirations:
            return None, f"No options available for {symbol}"

    except Exception as e:
        return None, f"Error: {str(e)}"

    unusual_rows = []

    for exp in expirations:
        try:
            chain = ticker.option_chain(exp)
            if chain is None:
                continue

            calls = chain.calls.copy()
            puts = chain.puts.copy()

            calls[['volume', 'openInterest']] = calls[['volume', 'openInterest']].fillna(0)
            puts[['volume', 'openInterest']] = puts[['volume', 'openInterest']].fillna(0)

            # Find highest volume contracts
            call_vol = calls[calls.volume > 0]
            put_vol = puts[puts.volume > 0]

            # Process calls
            if not call_vol.empty:
                max_call = call_vol.sort_values('volume', ascending=False).iloc[0]
                vol_to_oi = safe_divide(max_call.volume, max_call.openInterest)

                # Consider unusual if vol/OI > 4x
                if vol_to_oi > 4.0:
                    unusual_rows.append({
                        'expiration_date': exp,
                        'side': 'call',
                        'strike': float(max_call.strike),
                        'volume': int(max_call.volume),
                        'openInterest': int(max_call.openInterest),
                        'total_spent': int(float(max_call.lastPrice) * 100 * max_call.volume)
                    })

            # Process puts
            if not put_vol.empty:
                max_put = put_vol.sort_values('volume', ascending=False).iloc[0]
                vol_to_oi = safe_divide(max_put.volume, max_put.openInterest)

                if vol_to_oi > 4.0:
                    unusual_rows.append({
                        'expiration_date': exp,
                        'side': 'put',
                        'strike': float(max_put.strike),
                        'volume': int(max_put.volume),
                        'openInterest': int(max_put.openInterest),
                        'total_spent': int(float(max_put.lastPrice) * 100 * max_put.volume)
                    })

        except Exception as e:
            logger.warning(f"Error processing {exp}: {e}")
            continue

    if not unusual_rows:
        return pd.DataFrame(), None  # Return empty DF, not an error

    df = pd.DataFrame(unusual_rows)
    df['expiration_date'] = pd.to_datetime(df['expiration_date']).dt.normalize()

    return df, None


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


def get_live_chain_summary(symbol: str) -> dict:
    """
    Calculate total volume and premium spent across all expirations from live data.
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
    except Exception as e:
        logger.error(f"Failed to fetch live summary for {symbol}: {e}")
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

def make_live_option_chain_figure(
        symbol: str,
        show_unusual: bool = False
):
    """
    Create an option chain figure using live data from yfinance.
    Returns (figure, error_message, data_source)
    where data_source is either "live" or None if error.
    """
    from option_project_x.scripts.utils import (
        get_last_price_and_change,
        get_full_name,
        build_option_chain_layout,
        finalize_fig
    )
    from option_project_x.themes.app_theme import ThemeColors
    import plotly.graph_objects as go
    from html import escape

    symbol = symbol.strip().upper()

    # Get live data
    df, error = get_live_option_data(symbol)
    if error:
        return None, error, None

    # Get price info
    last_price, prev_close, chg_abs, chg_pct = get_last_price_and_change(symbol)

    # Prepare data for visualization
    labels = df['expiration_date'].dt.strftime('%Y-%m-%d').tolist()
    idx = np.arange(len(df))

    # Normalize for marker sizing
    all_oi = np.concatenate([df['call_OI_OI'], df['put_OI_OI']])
    if all_oi.size and all_oi.max() > all_oi.min():
        mi, ma = all_oi.min(), all_oi.max()
        norm = (all_oi - mi) / (ma - mi)
        half = len(df)
        call_norm, put_norm = norm[:half], norm[half:]
    else:
        call_norm = put_norm = np.ones(len(df))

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

    # Add last price line
    if last_price is not None:
        fig.add_hline(
            y=last_price,
            line=dict(color=ThemeColors.CURRENT_PRICE_LINE_COLOR, dash='dash'),
            annotation_text=f"Last Price: ${last_price:.2f}",
            annotation_position='top right',
            annotation_font_color=ThemeColors.TEXT_PRIMARY
        )

    # Add unusual volume annotations if requested (match utils.py look/feel)
    if show_unusual:
        uv_df, _ = get_live_unusual_volume(symbol)
        if uv_df is not None and not uv_df.empty:
            pos_map = {lbl: i for i, lbl in enumerate(labels)}
            shown = 0

            for _, row in uv_df.iterrows():
                if shown >= 5:
                    break

                key = row['expiration_date'].strftime('%Y-%m-%d')
                if key not in pos_map:
                    continue

                is_call = row['side'].lower() == 'call'
                pos = pos_map[key]

                # Compact formatting like utils.py
                vol_fmt = format_volume_compact(int(row['volume']))
                oi_fmt = format_volume_compact(int(row['openInterest']))
                spent_val = float(row.get('total_spent', 0.0))
                spent_fmt = format_money_compact(spent_val)

                # Multi-line annotation text (strike / qty+OI / $spent)
                annotation_text = (
                    f"${row['strike']:.0f} {row['side'].upper()}<br>"
                    f"Qty: {vol_fmt} / OI: {oi_fmt}<br>"
                    f"{spent_fmt}"
                )

                # Calls above, puts below (match offsets & borders from utils.py)
                ay = -40 if is_call else 40
                border_color = (
                    ThemeColors.LINE_CALL_COLOR if is_call else ThemeColors.LINE_PUT_COLOR
                )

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
                        family="Arial, sans-serif",
                    ),
                    align="center",
                    opacity=0.95,
                )

                # Emphasize the point (same marker styling as utils.py)
                fig.add_trace(
                    go.Scatter(
                        x=[pos],
                        y=[row['strike']],
                        mode='markers',
                        showlegend=False,
                        marker=dict(
                            size=22,
                            symbol='circle',
                            color=(
                                ThemeColors.POSITIVE_COLOR
                                if is_call
                                else ThemeColors.NEGATIVE_COLOR
                            ),
                            line=dict(width=3, color=ThemeColors.TEXT_ON_DARK),
                            opacity=0.9,
                        ),
                        hovertemplate=(
                            "<b>UNUSUAL VOLUME</b><br>"
                            f"Strike: ${row['strike']:.2f}<br>"
                            f"Vol: {vol_fmt}<br>"
                            f"OI: {oi_fmt}<br>"
                            f"Spent: {spent_fmt}<extra></extra>"
                        ),
                    )
                )
                shown += 1

    # Layout
    full_name = get_full_name(symbol)
    fig.update_layout(**build_option_chain_layout(
        symbol=symbol,
        full_name=full_name,
        last_price=last_price,
        idx=list(idx),
        labels=labels
    ))

    # Build title with LIVE indicator
    safe_name = escape(full_name)
    TICKER_SIZE_PX = 22
    NAME_SIZE_PX = 14

    ticker_html = f"<span style='font-weight:800; font-size:{TICKER_SIZE_PX}px'>{symbol}</span>"
    name_html = f"<span style='font-style:italic; font-size:{NAME_SIZE_PX}px'>{safe_name}</span>"
    live_badge = "<span style='background-color:#ff6b6b; padding:2px 6px; border-radius:3px; font-size:11px; font-weight:bold;'>LIVE</span>"

    price_html = ""
    if last_price is not None:
        price_html = f"${last_price:,.2f}"
        if chg_pct is not None:
            pct_color = ThemeColors.POSITIVE_COLOR if chg_pct > 0 else (
                ThemeColors.NEGATIVE_COLOR if chg_pct < 0 else ThemeColors.TEXT_PRIMARY
            )
            pct_html = f"<span style='color:{pct_color}'>{chg_pct:+.2f}%</span>"
            price_html = f"{price_html} ({pct_html})"

    title_parts = [f"{ticker_html} | {name_html}", live_badge]
    if price_html:
        title_parts.append(price_html)

    title_html = " | ".join(title_parts)

    current_title = (fig.layout.title.to_plotly_json() if fig.layout.title else {})
    fig.update_layout(title={**current_title, "text": title_html})

    # Add summary info box in upper right corner
    summary = get_live_chain_summary(symbol)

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

    finalize_fig(fig)
    return fig, None, "live"
