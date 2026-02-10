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

def replace_zeros_with_none(series: pd.Series) -> pd.Series:
    """Replace zero values with None so Plotly skips them in line plots."""
    return series.replace(0, None)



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

            # Sanitize data (add lastPrice too)
            calls[['volume', 'openInterest', 'lastPrice']] = calls[['volume', 'openInterest', 'lastPrice']].fillna(0)
            puts[['volume', 'openInterest', 'lastPrice']] = puts[['volume', 'openInterest', 'lastPrice']].fillna(0)

            # Get top 3 OI contracts
            call_OI = calls[calls.openInterest > 0]
            put_OI = puts[puts.openInterest > 0]

            # Calls - top 3
            if not call_OI.empty:
                calls_sorted = call_OI.sort_values('openInterest', ascending=False)
                call_strike_OI = float(calls_sorted.iloc[0].strike)
                call_volume_OI = int(calls_sorted.iloc[0].volume)
                call_OI_OI = int(calls_sorted.iloc[0].openInterest)
                # Premiums for top 3 calls by OI
                call_premium_OI = int(
                    calls_sorted.iloc[0].openInterest * float(calls_sorted.iloc[0].lastPrice) * 100) if len(
                    calls_sorted) > 0 else 0
                call_premium_OI_2nd = int(
                    calls_sorted.iloc[1].openInterest * float(calls_sorted.iloc[1].lastPrice) * 100) if len(
                    calls_sorted) > 1 else 0
                call_premium_OI_3rd = int(
                    calls_sorted.iloc[2].openInterest * float(calls_sorted.iloc[2].lastPrice) * 100) if len(
                    calls_sorted) > 2 else 0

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
                put_premium_OI = int(
                    puts_sorted.iloc[0].openInterest * float(puts_sorted.iloc[0].lastPrice) * 100) if len(
                    puts_sorted) > 0 else 0
                put_premium_OI_2nd = int(
                    puts_sorted.iloc[1].openInterest * float(puts_sorted.iloc[1].lastPrice) * 100) if len(
                    puts_sorted) > 1 else 0
                put_premium_OI_3rd = int(
                    puts_sorted.iloc[2].openInterest * float(puts_sorted.iloc[2].lastPrice) * 100) if len(
                    puts_sorted) > 2 else 0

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
                'call_premium_OI': call_premium_OI,
                'call_premium_OI_2nd': call_premium_OI_2nd,
                'call_premium_OI_3rd': call_premium_OI_3rd,
                'put_premium_OI': put_premium_OI,
                'put_premium_OI_2nd': put_premium_OI_2nd,
                'put_premium_OI_3rd': put_premium_OI_3rd,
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
        show_unusual: bool = False,
        highlight_expiry: str | None = None,
        highlight_structure: str | None = None,
        view_mode: str = "oi",   # <-- ADD THIS
):
    """
    Create an option chain figure using live data from yfinance.

    Mirrors the look/feel of utils.make_option_chain_figure:
      - Plots top 3 OI strikes per expiry (1st/2nd/3rd) for calls & puts
      - Adds last-price line
      - Adds unified "Top 3 Volume" annotations across ALL expirations (with special highlight for #1)
      - Optional subtle vrect highlight for a specific expiry

    Returns:
        (figure, error_message, data_source) where data_source is "live" or None if error.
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

    symbol = (symbol or "").strip().upper()

    # Get live data
    df, error = get_live_option_data(symbol)
    if error:
        return None, error, None

    # Robust last/prev and daily change
    last_price, prev_close, chg_abs, chg_pct = get_last_price_and_change(symbol)

    # Prepare data for visualization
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
    for col in (
        'call_strike_OI', 'put_strike_OI',
        'call_strike_OI_2nd', 'call_strike_OI_3rd',
        'put_strike_OI_2nd', 'put_strike_OI_3rd'
    ):
        if col in df.columns:
            df[col] = replace_zeros_with_none(df[col])

    view_mode = (view_mode or "oi").strip().lower()
    if view_mode not in ("oi", "premium"):
        view_mode = "oi"

    # Choose the sizing series (match utils.make_option_chain_figure)
    if view_mode == "premium":
        call_data_1st = df["call_premium_OI"].fillna(0)
        call_data_2nd = df["call_premium_OI_2nd"].fillna(0)
        call_data_3rd = df["call_premium_OI_3rd"].fillna(0)

        put_data_1st = df["put_premium_OI"].fillna(0)
        put_data_2nd = df["put_premium_OI_2nd"].fillna(0)
        put_data_3rd = df["put_premium_OI_3rd"].fillna(0)
    else:
        call_data_1st = df["call_OI_OI"].fillna(0)
        call_data_2nd = df["call_OI_OI_2nd"].fillna(0)
        call_data_3rd = df["call_OI_OI_3rd"].fillna(0)

        put_data_1st = df["put_OI_OI"].fillna(0)
        put_data_2nd = df["put_OI_OI_2nd"].fillna(0)
        put_data_3rd = df["put_OI_OI_3rd"].fillna(0)

    def _pair_sizes(call_series, put_series, floor: float, peak: float):
        call_vals = pd.to_numeric(call_series, errors="coerce").fillna(0).astype(float).values
        put_vals = pd.to_numeric(put_series, errors="coerce").fillna(0).astype(float).values

        all_vals = np.concatenate([call_vals, put_vals])

        if all_vals.size == 0 or np.nanmax(all_vals) <= 0:
            return (
                np.full(len(call_vals), floor, dtype=float),
                np.full(len(put_vals), floor, dtype=float),
            )

        mi = float(np.nanmin(all_vals))
        ma = float(np.nanmax(all_vals))

        if ma == mi:
            call_norm = np.ones(len(call_vals), dtype=float)
            put_norm = np.ones(len(put_vals), dtype=float)
        else:
            norm = (all_vals - mi) / (ma - mi)
            half = len(call_vals)
            call_norm = norm[:half]
            put_norm = norm[half:]

        call_sizes = floor + call_norm * (peak - floor)
        put_sizes = floor + put_norm * (peak - floor)
        return call_sizes, put_sizes

    # PRIMARY
    call_sizes, put_sizes = _pair_sizes(
        call_data_1st, put_data_1st,
        ThemeColors.SIZE_FLOOR, ThemeColors.SIZE_PEAK
    )

    # SECONDARY
    call_sizes_2nd, put_sizes_2nd = _pair_sizes(
        call_data_2nd, put_data_2nd,
        ThemeColors.SIZE_FLOOR_2ND, ThemeColors.SIZE_PEAK_2ND
    )

    # TERTIARY
    call_sizes_3rd, put_sizes_3rd = _pair_sizes(
        call_data_3rd, put_data_3rd,
        ThemeColors.SIZE_FLOOR_3RD, ThemeColors.SIZE_PEAK_3RD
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
                color=ThemeColors.CALL_MARKER_TRANSPARENT,
                line=dict(width=2.2, color=ThemeColors.LINE_CALL_COLOR)
            ),
            customdata=np.stack([df['call_volume_OI'], df['call_OI_OI']], axis=-1),
            hovertemplate=(
                    'CALL $%{y:.2f}<br>'
                    'Vol: %{customdata[0]}<br>'
                    'OI: %{customdata[1]}<br>'
                    'Premium: ' + df['call_premium_OI'].apply(lambda x: format_money_compact(float(x))) +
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
                color=ThemeColors.PUT_MARKER_TRANSPARENT,
                line=dict(width=2.2, color=ThemeColors.LINE_PUT_COLOR)
            ),
            customdata=np.stack([df['put_volume_OI'], df['put_OI_OI']], axis=-1),
            hovertemplate=(
                    'PUT $%{y:.2f}<br>'
                    'Vol: %{customdata[0]}<br>'
                    'OI: %{customdata[1]}<br>'
                    'Premium: ' + df['put_premium_OI'].apply(lambda x: format_money_compact(float(x))) +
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

    # Add 2nd/3rd largest OI with smaller markers + lines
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
            hovertemplate='2nd CALL $%{y:.2f}<br>OI: ' + df['call_OI_OI_2nd'].astype(str) + '<extra></extra>',
            connectgaps=True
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
            hovertemplate='3rd CALL $%{y:.2f}<br>OI: ' + df['call_OI_OI_3rd'].astype(str) + '<extra></extra>',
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
                color=ThemeColors.PUT_MARKER_TRANSPARENT,
                line=dict(width=1.5, color=ThemeColors.LINE_PUT_COLOR)
            ),
            opacity=0.5,
            hovertemplate='2nd PUT $%{y:.2f}<br>OI: ' + df['put_OI_OI_2nd'].astype(str) + '<extra></extra>',
            connectgaps=True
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
            hovertemplate='3rd PUT $%{y:.2f}<br>OI: ' + df['put_OI_OI_3rd'].astype(str) + '<extra></extra>',
            connectgaps=True
        )
    )

    # Highlight expiration date band (optional)
    if highlight_idx is not None:
        structure = (highlight_structure or "").strip().upper()
        shade = {
            "BULLISH": "rgba(50, 168, 82, 0.16)",
            "BEARISH": "rgba(222, 53, 87, 0.16)",
        }.get(structure, "rgba(138, 43, 226, 0.12)")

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

    # Unified annotation system: Top 3 volume contracts (live)
    summary = get_live_chain_summary(symbol)
    top_contracts = summary.get('top_volume_contracts', [])

    if top_contracts:
        pos_map = {lbl: i for i, lbl in enumerate(labels)}

        for rank, contract in enumerate(top_contracts[:3], start=1):
            exp_key = contract['expiration']
            key = pd.to_datetime(exp_key).strftime('%Y-%m-%d')
            if key not in pos_map:
                continue

            pos = pos_map[key]
            strike = float(contract['strike'])
            side = (contract['side'] or '').upper()
            volume = int(contract['volume'])
            spent = float(contract.get('spent', 0))

            is_call = side == 'CALL'
            vol_fmt = format_volume_compact(volume)
            spent_fmt = format_money_compact(spent)

            annotation_text = (
                f"${strike:.0f} {side}<br>"
                f"Vol: {vol_fmt}<br>"
                f"{spent_fmt}"
            )

            ay = -45 if is_call else 45
            border_color = ThemeColors.LINE_CALL_COLOR if is_call else ThemeColors.LINE_PUT_COLOR

            # Special light blue background for #1 ranked contract
            if rank == 1:
                bg_color = "rgba(100, 180, 255, 0.95)"
                border_width = 3.0
                font_size = 11
            else:
                bg_color = ThemeColors.ANNOTATION_BG
                border_width = 2.5
                font_size = 10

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
                    family="Arial, sans-serif"
                ),
                align="center",
                opacity=0.95
            )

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

    if highlight_expiry:
        title_parts.append(f"Expiry: {highlight_expiry}")

    title_html = " | ".join(title_parts)

    current_title = (fig.layout.title.to_plotly_json() if fig.layout.title else {})
    fig.update_layout(title={**current_title, "text": title_html})

    finalize_fig(fig)
    return fig, None, "live"
