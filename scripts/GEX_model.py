# File: option_project_x/scripts/GEX_model.py
"""
Gamma Exposure (GEX) calculation module.
Calculates per-contract gamma and aggregates into directional GEX profiles.
"""

import logging
import numpy as np
import pandas as pd
from scipy.stats import norm
from typing import Tuple, Dict, List

logger = logging.getLogger(__name__)

# ============================================================================
# CONSTANTS
# ============================================================================

DAYS_PER_YEAR = 365
NEAR_MONEY_RANGE = 0.05  # ±5% from spot = "gamma zone"
SIGNIFICANT_GEX = 1e9  # $1B+ gamma exposure = notable
RISK_FREE_RATE = 0.05  # 5% risk-free rate assumption

# GEX regime thresholds
STRONG_NEGATIVE_GEX = -5e8
STRONG_POSITIVE_GEX = 5e8


# ============================================================================
# CORE GAMMA CALCULATIONS
# ============================================================================

def black_scholes_gamma(S: float, K: float, T: float, sigma: float, r: float = RISK_FREE_RATE) -> float:
    """
    Calculate gamma using Black-Scholes formula.

    Gamma measures the rate of change of delta with respect to underlying price.
    Peak gamma occurs ATM and decays as options move OTM/ITM or approach expiry.

    Args:
        S: Spot price (current stock price)
        K: Strike price
        T: Time to expiry in years
        sigma: Implied volatility (annualized, as decimal, e.g., 0.25 = 25%)
        r: Risk-free rate (default 5%)

    Returns:
        Gamma value (per $1 move in underlying)

    Formula:
        Γ = N'(d1) / (S × σ × √T)
        where N'(d1) = standard normal PDF at d1
    """
    # Boundary conditions
    if T <= 0 or sigma <= 0 or S <= 0 or K <= 0:
        return 0.0

    try:
        # Calculate d1 from Black-Scholes
        d1 = (np.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * np.sqrt(T))

        # Standard normal PDF at d1
        n_prime_d1 = norm.pdf(d1)

        # Gamma formula
        gamma = n_prime_d1 / (S * sigma * np.sqrt(T))

        return gamma

    except (ValueError, ZeroDivisionError, OverflowError) as e:
        logger.warning(f"Gamma calculation error: S={S}, K={K}, T={T}, σ={sigma} | {e}")
        return 0.0


def safe_dte(expiration_date, default_dte: int = 30) -> int:
    """
    Robust DTE calculation from expiration_date.
    Guarantees tz-naive subtraction to avoid tz-aware vs tz-naive errors.
    """
    try:
        exp_dt = pd.to_datetime(expiration_date, errors="raise")

        # If list-like, take first element
        if not isinstance(exp_dt, pd.Timestamp) and hasattr(exp_dt, "__len__"):
            exp_dt = exp_dt[0]

        # Make exp_dt tz-naive
        if isinstance(exp_dt, pd.Timestamp):
            if exp_dt.tzinfo is not None:
                exp_dt = exp_dt.tz_convert(None)  # convert to naive UTC
        else:
            exp_dt = pd.Timestamp(exp_dt)

        # Make "today" tz-naive
        today = pd.Timestamp.now(tz="UTC").tz_convert(None)

        dte = (exp_dt.normalize() - today.normalize()).days
        return max(int(dte), 0)

    except Exception as e:
        logger.warning(
            f"Could not compute DTE from expiration={expiration_date!r}; "
            f"using {default_dte} DTE default. Error={type(e).__name__}: {e}"
        )
        return default_dte


def dte_weight(dte: float, half_life_days: float = 21.0) -> float:
    """Exponential decay weight. DTE in calendar days."""
    dte = max(float(dte), 0.0)
    return float(np.exp(-dte / float(half_life_days)))

def calculate_contract_gex(
        strike: float,
        oi: int,
        iv: float,
        dte: int,
        option_type: str,
        spot_price: float
) -> Tuple[float, float]:
    """
    Calculate gamma and dollar GEX for a single option contract.

    Key insight: Market makers are typically SHORT the options retail buys.
    - Retail buys calls → MM sells calls → MM has NEGATIVE gamma
    - Retail buys puts → MM sells puts → MM has NEGATIVE gamma

    Negative gamma → MM must hedge by buying into rallies, selling into dips
                   → This AMPLIFIES price moves (volatility expansion)

    Positive gamma → MM hedges opposite direction
                   → This DAMPENS price moves (volatility compression)

    Args:
        strike: Strike price
        oi: Open interest (# of contracts)
        iv: Implied volatility (decimal, e.g., 0.30 = 30%)
        dte: Days to expiry
        option_type: 'call' or 'put'
        spot_price: Current underlying price

    Returns:
        (gamma_per_contract, dollar_gex)
        - gamma: Theoretical gamma value
        - dollar_gex: Notional dollar exposure (gamma × OI × 100 × spot²)
    """
    # Validation
    if dte <= 0 or iv <= 0 or oi == 0 or spot_price <= 0:
        return 0.0, 0.0

    # Convert DTE to years
    T = dte / DAYS_PER_YEAR

    # Calculate theoretical gamma
    gamma = black_scholes_gamma(spot_price, strike, T, iv)

    # Dollar gamma exposure (per $1 move in underlying)
    # Formula: Gamma × OI × 100 (shares per contract) × Spot²
    # We apply spot² to normalize the impact

    # Dealer positioning assumption (they're short most retail flow)
    # This gives us MARKET MAKER's gamma exposure, which drives hedging flows
    if option_type.lower() == 'call':
        # Retail long calls → Dealers short calls → Negative gamma for dealers
        dollar_gex = -gamma * oi * 100 * spot_price ** 2
    else:
        # Retail long puts → Dealers short puts → Negative gamma for dealers
        dollar_gex = -gamma * oi * 100 * spot_price ** 2

    return gamma, dollar_gex


# ============================================================================
# REGIME CLASSIFICATION
# ============================================================================

def classify_gex_regime(net_gex: float, spot_price: float) -> Tuple[str, float]:
    """
    Classify the current gamma regime and measure its strength.

    Args:
        net_gex: Aggregate net dollar GEX across all strikes
        spot_price: Current price (used for normalization)

    Returns:
        (regime_type, strength_score)
        - regime_type: 'NEGATIVE_GAMMA', 'POSITIVE_GAMMA', or 'NEUTRAL'
        - strength_score: 0-5+ scale of regime intensity

    Regime Interpretation:
    - NEGATIVE_GAMMA: Dealers must hedge in direction of move
                      → Price accelerates (breakouts/breakdowns amplify)
                      → High volatility environment

    - POSITIVE_GAMMA: Dealers hedge against the move
                      → Price dampens (mean reversion)
                      → Low volatility environment (pinning near strikes)

    - NEUTRAL: Balanced or insufficient GEX to materially impact flows
    """
    threshold = SIGNIFICANT_GEX

    if net_gex < -threshold:
        # Negative gamma regime (volatile, trending)
        strength = min(abs(net_gex) / threshold, 5.0)
        return 'NEGATIVE_GAMMA', strength

    elif net_gex > threshold:
        # Positive gamma regime (stable, mean-reverting)
        strength = min(net_gex / threshold, 5.0)
        return 'POSITIVE_GAMMA', strength

    else:
        # Neutral regime (no strong gamma forces)
        return 'NEUTRAL', 0.0


def calculate_gex_multiplier(
        net_gex: float,
        pct_from_spot: float,
        regime: Tuple[str, float],
        avg_oi: float
) -> float:
    """
    Calculate GEX impact multiplier for scoring integration.

    This multiplier adjusts your existing Top Plays score to account for
    whether large OI will accelerate or dampen price action.

    Args:
        net_gex: Net dollar GEX
        pct_from_spot: Percentage distance from current price (e.g., 0.15 = 15% OTM)
        regime: (regime_type, strength) from classify_gex_regime()
        avg_oi: Average open interest (for scaling context)

    Returns:
        Multiplier (0.3x - 3.0x range)
        - >1.0 = GEX amplifies the play (negative gamma accelerator)
        - <1.0 = GEX dampens the play (positive gamma pin)
        - ~1.0 = GEX is neutral

    Logic:
        1. Negative gamma near spot with large OI = strong accelerator (2-3x)
        2. Positive gamma near spot with large OI = strong dampener (0.3-0.5x)
        3. Far OTM plays decay multiplier regardless of regime
    """
    regime_type, strength = regime

    # Distance decay: closer to spot = higher impact
    # Exponential decay with NEAR_MONEY_RANGE as the characteristic distance
    distance_factor = np.exp(-abs(pct_from_spot) / NEAR_MONEY_RANGE)

    if regime_type == 'NEGATIVE_GAMMA':
        # Accelerator regime
        # Base multiplier increases with regime strength
        base_mult = 1.5 + (strength * 0.3)  # Range: 1.5x - 3.0x
        return min(base_mult * distance_factor, 3.0)

    elif regime_type == 'POSITIVE_GAMMA':
        # Dampener regime
        # Base multiplier decreases with regime strength
        base_mult = 0.7 - (strength * 0.08)  # Range: 0.7x - 0.3x
        return max(base_mult * distance_factor, 0.3)

    else:
        # Neutral regime - minimal adjustment
        return 1.0


# ============================================================================
# AGGREGATION & REPORTING
# ============================================================================

def process_ticker_gex_from_dataframes(
        ticker_symbol: str,
        calls_df: pd.DataFrame,
        puts_df: pd.DataFrame,
        spot_price: float,
        expiration_date: str
) -> Dict:
    """
    Calculate GEX metrics from raw option chain dataframes (yfinance format).

    This is the main entry point for ingest-time GEX calculation.
    Called from query_options.py during the initial data pull.

    Args:
        ticker_symbol: Stock ticker
        calls_df: DataFrame with columns: strike, openInterest, impliedVolatility, volume
        puts_df: DataFrame with columns: strike, openInterest, impliedVolatility, volume
        spot_price: Current stock price
        expiration_date: Expiration date string (YYYY-MM-DD)

    Returns:
        Dictionary with GEX analysis:
        {
            'ticker': str,
            'expiration_date': str,
            'spot_price': float,
            'total_call_gex': float,
            'total_put_gex': float,
            'net_gex': float,
            'gex_regime': str,
            'gex_strength': float,
            'gamma_weighted_strike_call': float,  # Gamma-weighted avg call strike
            'gamma_weighted_strike_put': float,   # Gamma-weighted avg put strike
            'call_gamma_sum': float,
            'put_gamma_sum': float,
        }
    """
    # Calculate DTE
    dte = safe_dte(expiration_date, default_dte=30)

    # Process calls
    call_results = []
    for _, row in calls_df.iterrows():
        gamma, dollar_gex = calculate_contract_gex(
            strike=row['strike'],
            oi=row['openInterest'],
            iv=row['impliedVolatility'],
            dte=dte,
            option_type='call',
            spot_price=spot_price
        )
        call_results.append({
            'strike': row['strike'],
            'gamma': gamma,
            'dollar_gex': dollar_gex,
            'oi': row['openInterest']
        })

    # Process puts
    put_results = []
    for _, row in puts_df.iterrows():
        gamma, dollar_gex = calculate_contract_gex(
            strike=row['strike'],
            oi=row['openInterest'],
            iv=row['impliedVolatility'],
            dte=dte,
            option_type='put',
            spot_price=spot_price
        )
        put_results.append({
            'strike': row['strike'],
            'gamma': gamma,
            'dollar_gex': dollar_gex,
            'oi': row['openInterest']
        })

    # Aggregate metrics
    call_gex_df = pd.DataFrame(call_results, columns=["strike", "gamma", "dollar_gex", "oi"])
    put_gex_df = pd.DataFrame(put_results, columns=["strike", "gamma", "dollar_gex", "oi"])

    total_call_gex = call_gex_df['dollar_gex'].sum()
    total_put_gex = put_gex_df['dollar_gex'].sum()
    net_gex = total_call_gex + total_put_gex

    call_gamma_sum = call_gex_df['gamma'].sum()
    put_gamma_sum = put_gex_df['gamma'].sum()

    # Classify regime
    regime_type, strength = classify_gex_regime(net_gex, spot_price)

    # Gamma-weighted average strikes (where is gamma concentrated?)
    def gamma_weighted_strike(df):
        if df['gamma'].sum() == 0:
            return 0.0
        return (df['strike'] * df['gamma']).sum() / df['gamma'].sum()

    gamma_weighted_call_strike = gamma_weighted_strike(call_gex_df)
    gamma_weighted_put_strike = gamma_weighted_strike(put_gex_df)

    return {
        'ticker': ticker_symbol,
        'expiration_date': expiration_date,
        'spot_price': spot_price,
        'total_call_gex': float(total_call_gex),
        'total_put_gex': float(total_put_gex),
        'net_gex': float(net_gex),
        'gex_regime': regime_type,
        'gex_strength': float(strength),
        'gamma_weighted_strike_call': float(gamma_weighted_call_strike),
        'gamma_weighted_strike_put': float(gamma_weighted_put_strike),
        'call_gamma_sum': float(call_gamma_sum),
        'put_gamma_sum': float(put_gamma_sum),
        'days_to_expiry': dte,
    }


def calculate_gex_score(
        gex_data: Dict,
        market_structure_data: Dict
) -> Dict:
    """
    Calculate final GEX-aware score by combining GEX analysis with
    existing Top Plays (market_structure) logic.

    This creates the ranking for GEX_viewer.py.

    Args:
        gex_data: Output from process_ticker_gex_from_dataframes()
        market_structure_data: Row from your market_structure_report table

    Returns:
        Enhanced dict with gex_adjusted_score and interpretation
    """
    # Extract key metrics
    net_gex = gex_data['net_gex']
    regime = (gex_data['gex_regime'], gex_data['gex_strength'])
    spot = gex_data['spot_price']

    # Calculate distance from spot
    # Use the max OI strike from market_structure as the reference point
    max_call_strike = market_structure_data.get('max_call_strike', spot)
    max_put_strike = market_structure_data.get('max_put_strike', spot)
    mid_strike = (max_call_strike + max_put_strike) / 2

    pct_from_spot = (mid_strike / spot) - 1 if spot > 0 else 0

    # Get base market structure score
    base_score = market_structure_data.get('final_score', 0)
    avg_oi = market_structure_data.get('avg_oi', 0)

    # Calculate GEX multiplier
    gex_mult = calculate_gex_multiplier(net_gex, pct_from_spot, regime, avg_oi)

    # Final GEX-adjusted score
    gex_adjusted_score = base_score * gex_mult

    # Interpretation logic
    regime_type = regime[0]
    structure = market_structure_data.get('structure', 'NEUTRAL')

    if regime_type == 'NEGATIVE_GAMMA':
        if structure == 'BULLISH':
            interpretation = 'ACCELERATOR_BULLISH'  # Breakout potential
        else:
            interpretation = 'ACCELERATOR_BEARISH'  # Breakdown potential
    elif regime_type == 'POSITIVE_GAMMA':
        if abs(pct_from_spot) < NEAR_MONEY_RANGE:
            interpretation = 'PIN_RISK'  # Price likely to stick near strikes
        else:
            interpretation = 'DAMPENER'  # Mean reversion likely
    else:
        interpretation = 'NEUTRAL'

    return {
        **gex_data,
        'base_score': base_score,
        'gex_multiplier': gex_mult,
        'gex_adjusted_score': gex_adjusted_score,
        'interpretation': interpretation,
        'structure': structure,
    }


def build_ticker_summary(
    gex_rows_df: pd.DataFrame,
    near_term_cutoff: int = 30,
    half_life_days: float = 21.0,
    significant_gex: float = 1e9,
) -> pd.DataFrame:
    """
    Returns a ticker-level summary DF while keeping your per-exp table unchanged.
    """

    df = gex_rows_df.copy()

    # Normalize column names if needed
    required = ["ticker", "expiration_date", "net_gex", "gex_regime", "days_to_expiry"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"build_ticker_summary missing required columns: {missing}")

    # Ensure numeric
    df["days_to_expiry"] = pd.to_numeric(df["days_to_expiry"], errors="coerce").fillna(0).astype(int)
    df["net_gex"] = pd.to_numeric(df["net_gex"], errors="coerce").fillna(0.0)

    # Weighting
    df["w"] = df["days_to_expiry"].apply(lambda x: dte_weight(x, half_life_days))
    df["w_net_gex"] = df["net_gex"] * df["w"]
    df["abs_net_gex"] = df["net_gex"].abs()

    summaries = []

    for ticker, g in df.groupby("ticker", sort=False):
        # Dominant expiry by absolute (unweighted) net_gex
        top_idx = g["abs_net_gex"].idxmax()
        top = df.loc[top_idx]

        # Contribution concentration (use abs to avoid cancellation)
        abs_sum = float(g["abs_net_gex"].sum())
        dominant_contrib = float(top["abs_net_gex"] / abs_sum) if abs_sum > 0 else 0.0

        # Near-term (<= cutoff) weighted net gex
        near = g[g["days_to_expiry"] <= near_term_cutoff]
        near_term_net = float(near["w_net_gex"].sum()) if not near.empty else 0.0

        # All-term weighted net gex (context)
        all_term_net = float(g["w_net_gex"].sum())

        # Classify ticker-level regime using near-term weighted net
        if near_term_net < -significant_gex:
            ticker_regime = "NEGATIVE_GAMMA"
        elif near_term_net > significant_gex:
            ticker_regime = "POSITIVE_GAMMA"
        else:
            ticker_regime = "NEUTRAL"

        summaries.append({
            "ticker": ticker,
            "ticker_regime": ticker_regime,
            "near_term_net_gex_w": near_term_net,
            "all_term_net_gex_w": all_term_net,
            "dominant_expiry": str(top["expiration_date"]),
            "dominant_dte": int(top["days_to_expiry"]),
            "dominant_expiry_net_gex": float(top["net_gex"]),
            "dominant_expiry_regime": str(top["gex_regime"]),
            "dominant_contribution": dominant_contrib,
            "num_expirations": int(len(g)),
        })

    out = pd.DataFrame(summaries)

    # Useful sorting: strongest near-term accelerator/dampener at top
    out["abs_near_term_net_gex_w"] = out["near_term_net_gex_w"].abs()
    out = out.sort_values(["abs_near_term_net_gex_w", "dominant_contribution"], ascending=False)\
             .drop(columns=["abs_near_term_net_gex_w"])\
             .reset_index(drop=True)

    return out
    