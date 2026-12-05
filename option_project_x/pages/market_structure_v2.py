"""
Strike Nodes - paired call/put premium concentrations, and where they sit
relative to spot.

WHAT THIS PAGE LOOKS FOR
------------------------
A "node" is a single strike (or a pair of strikes within a hair of each
other) carrying large OPEN INTEREST PREMIUM on BOTH the call and the put
side at the same expiration. The working thesis is that price tends to
gravitate toward such a strike, and that a node sitting well above spot is
therefore an upside target.

    META  2028-01-21   CALL $1000 / PUT $1020   node $1008, +50% above spot
    CRML  2028-01-21   CALL $10   / PUT $10     node $10,   +29% above spot
    PL    2028-01-21   CALL $30   / PUT $30     node $30,   +79% above spot

This replaces the previous v2 content (whole-chain OTM premium skew). The
skew measure is still computed and shown as a context column so the two
reads can be compared, but it no longer drives the ranking.

TWO DOLLAR BASES, AND WHICH ONE DOES WHAT
-----------------------------------------
This is the single most important thing about this page.

    EXTRINSIC  ranks.    Time value only. A rough gamma proxy, since both
                         extrinsic and gamma peak ATM and decay either way.
                         This is what decides the row order, always.
    TOTAL      measures. Cash actually paid, intrinsic included. This is what
                         the Call $ / Put $ / Node $ columns and the size
                         floors use by default, because it is the honest
                         answer to "how much money is sitting there".

The sidebar's "Leg $ basis" radio switches the second one. It never switches
the first, which is why row order does not track Node $ under TOTAL.

`*_premium_OI` in the snapshot is openInterest x lastPrice x 100. For an
in-the-money contract most of lastPrice is INTRINSIC value - the mechanical
difference between strike and spot - not a bet on anything. Measured on raw
premium, the put leg of a node is almost always the deep-ITM one and its
premium is mostly an accounting identity.

Worked example, META 2028-01-21 with spot at $752.50:

    PUT $1020   OI 10,022   lastPrice $360.00
                raw premium                 $360,792,000
                intrinsic ($1020 - $752.50) $267.50/contract  = 86% of it
                extrinsic at mid                            $42,894,160

The headline $360M is 86% intrinsic. The genuine extrinsic bet is $42.9M,
an eighth of the number. Across the whole Sep-18 snapshot, 45% of all stored
top-3 premium is intrinsic value.

So the RANKING uses extrinsic only:

    lastPrice = premium_OI / (OI x 100)          # backed out of storage
    intrinsic = max(0, spot - K)   for calls
                max(0, K - spot)   for puts
    extrinsic = max(0, lastPrice - intrinsic) x OI x 100

That arithmetic uses only columns already in every snapshot, so this page
needs no ingest change and works on the whole archive.

BUT EXTRINSIC IS THE WRONG RULER FOR THE SIZE FLOORS
----------------------------------------------------
Extrinsic collapses as a leg goes deep ITM, which is precisely what happens
to the put leg once spot runs away from a node. So a floor denominated in
extrinsic is biased against the nodes spot has already moved away from -
the ones most worth finding.

    VKTX 2027-12-17   spot $28.74   CALL $60 / PUT $60   gap 0.00%
        CALL  OI 9,268   $7,182,700   (OTM, all time value)
        PUT   OI   521   $1,737,535 paid, of which $108,889 is time value
        node  $8,920,235 total  /  $7,291,589 extrinsic

    The $250K weaker-leg floor saw $108,889 and discarded the whole node.
    Measured on total premium the same leg is $1.74M and the node ranks 14th.

Ranking on total premium is NOT the answer either. Across the Sep-18
snapshot, a gross-ranked top 25 is a median 76% pure intrinsic - KWEB 97%,
NKE 94%, GME 89%, IBM 89% - all deep-ITM puts with trivial call sides.
Those are synthetic short stock: delta about -1, gamma about 0, no pull on
price at all. Hence the split: extrinsic ranks, total measures.

HOW THE NODE IS PICKED
----------------------
The snapshot stores the top 3 strikes by OI on each side, so there are 9
possible call/put pairings per expiration. Every pairing is scored and the
best one wins:

    strength  = sqrt(extrinsic_call x extrinsic_put)
                Geometric mean, so BOTH legs have to be real. A giant call
                leg paired with a trivial put leg is not a node, and sum()
                would have let it look like one.

    tightness = exp(-(gap / 0.03)^2)     gap = |Kc - Kp| / spot
                Same strike scores 1.0 and decays smoothly. Normalised by
                spot, so $20 apart on META (2.7%) and $0.50 apart on a $8
                stock (6%) are judged on the same scale.

    conc      = (OI_call + OI_put) / (call_OI_sum + put_OI_sum)
                What share of the whole chain's open interest sits at this
                node. This is what stops the ranking from being a list of
                mega-caps: absolute dollars always surface QQQ and NVDA,
                concentration surfaces the chains where the node actually
                dominates its own chain.

    score     Three are offered on the "Rank by" dropdown, all extrinsic:
                blend   = node $ x tightness x share of chain premium
                dollars = node $ x tightness
                share   = share of chain premium x tightness

Distance from spot is deliberately NOT in the score. It is a displayed
column and a filter, because whether a node is "reachable" depends on DTE
and the stock's volatility, neither of which this page models.

LEAN - ONE SIDE OUTWEIGHING THE OTHER
-------------------------------------
Still a node (both legs present, strikes tight), but one side dominates.

    lean = call OI / put OI at the node, shown signed:
           +5.0  calls outweigh puts 5:1
           -5.0  puts outweigh calls 5:1
           +1.0  balanced

Measured in CONTRACTS, not dollars, on purpose. Dollar ratios mostly
report which leg is in the money - the ITM leg costs more per contract from
intrinsic alone. Oct-07 snapshot, 1,014 tight nodes >= $2M, median call:put
ratio by where the node sits:

    node vs spot      total $    extrinsic $    contracts
    >30% below         67.9          4.8           1.15
    at the money        1.05         1.11          0.99
    >30% above          0.32         3.17          1.75

Total-dollar ratio vs distance from spot: Spearman -0.68. Contracts are the
premium ratio with the price-per-contract difference taken out. Call $ and
Put $ stay on screen, so the dollars are still visible beside the lean.

THE PICKER CHANGES IN LEAN MODE. The default picker scores pairs on
sqrt(Ec x Ep), which rewards balanced legs - so a big lopsided pair loses to
a smaller balanced one. On Oct-07 that hid 18 tight nodes >= $2M, e.g. OWL
2026-11-20 12C/12P (90,887 puts, $29.4M) lost to 11C/11P ($11.6M). With a
lean filter on, pairs are scored on (Ec + Ep) instead, so the dominant leg
leads and the tightness kernel still demands a counter-leg at the same
strike. The weaker-leg floor is what keeps a 300:1 "node" with a token
opposite leg out.

SEEING THE WHOLE TICKER - C/P TALLY AND TICKER SEARCH
-----------------------------------------------------
Filters split into NODE filters (what counts as a node: DTE/months, chain
OI, gap, dollar floors, share) and VIEW filters (direction, distance, lean
side). A ticker can have a call-heavy node in one expiry and put-heavy nodes
in two others; the view filters hide the opposite ones.

    C/P column     on every row: that ticker's call-heavy / put-heavy node
                   count across ALL its expiries, node filters only, at the
                   Lean box's r:1. "1C 2P" under Call-heavy = two put-heavy
                   nodes elsewhere for the same name.
    Ticker search  drill-down. Shows every node for the typed tickers, oldest
                   expiry first, view filters set aside, Expiry and Node
                   columns shown. Clear it to get the ranked list back.

Both always use the lean picker, so the counts match what search shows.

WHAT THE DATA SAYS SO FAR
-------------------------
Tested Sep 11 -> Sep 18 (one week, both snapshots at matched capture times):
names whose best node sat >5% above spot returned a median of -2.35% against
a universe median of -1.52%, and the score showed no rank correlation with
return (Spearman 0.027, p=0.57, n=469).

The cohort mean looked spectacular at +10.1%, but that was two reverse
splits - NFE 0.33 -> 12.48 and OPTT 0.10 -> 2.13 - being read as returns.
Excluding the five largest, the mean is -2.12% against a universe +2.08%.

One week is not a test. But it is not yet evidence either, so treat the
ranking as a hypothesis generator, not a signal, until it has been run
across the archive.

A NOTE ON THE MECHANISM
-----------------------
Pinning toward high-OI strikes is a real, documented effect, but it is
driven by dealer gamma hedging and gamma is concentrated near expiration.
All three motivating examples are 2028 LEAPS, where per-contract gamma is
very small. Whatever is going on with those, it is unlikely to be the
pinning mechanism - more likely large directional LEAP positioning, which
reflects a view rather than creating one. Worth keeping in mind when the
backtest is built: near-dated nodes and long-dated nodes may behave nothing
alike and should be bucketed separately.
"""

import logging
import re
from functools import lru_cache

import dash
import numpy as np
import pandas as pd
import sqlite3
import dash_bootstrap_components as dbc
from dash import html, dcc, dash_table, Input, Output, State, no_update
from dash.dash_table.Format import Format, Group, Scheme, Symbol

from option_project_x.themes.app_theme import (
    TABLE_STYLE_CELL,
    TABLE_STYLE_HEADER,
    TABLE_STYLE_TABLE,
    placeholder_fig,
    fit_to_container,
    GRAPH_HEIGHT,
    ThemeColors,
    Fonts,
    px,
)
from option_project_x.scripts.utils import make_option_chain_figure, format_money_3sig
from option_project_x.scripts.db_utils import get_latest_db

logger = logging.getLogger(__name__)

dash.register_page(__name__, path="/market-structure-v2", name="Nodes")

MONEY_FMT = Format(
    symbol=Symbol.yes, symbol_prefix="$", group=Group.yes,
    group_delimiter=",", scheme=Scheme.fixed, precision=0,
)
F1 = Format(scheme=Scheme.fixed, precision=1)
F2 = Format(scheme=Scheme.fixed, precision=2)

# The table shows these text columns; sorting on them uses the numbers behind.
DISPLAY_TO_NUMERIC = {"call_prem_fmt": "call_prem", "put_prem_fmt": "put_prem"}

# ── Tunables ──────────────────────────────────────────────────────────────────
MIN_DTE = 15            # same floor the old v2 used
MIN_CHAIN_OI = 5000     # combined call+put OI on the expiration
GAP_SIGMA = 0.03        # 3% of spot = 1 sigma in the tightness kernel
RANKS = ["", "_2nd", "_3rd"]

# Whole-chain premium columns. Added by a later ingest revision, so older
# snapshots will not have them - probed for, with an OTM-totals fallback.
CHAIN_PREM_COLS = ["call_chain_oi_premium", "put_chain_oi_premium"]


def _available_columns(conn, table: str) -> set:
    try:
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    except Exception as e:
        logger.warning(f"Could not read schema for {table}: {e}")
        return set()


def _leg(df, side: str, rank: str, spot: pd.Series):
    """
    One stored contract slot, decomposed.

    Returns (strike, open_interest, extrinsic_dollars, total_dollars).

    Both bases come back because they answer different questions and the page
    needs each. Extrinsic is the gamma proxy and drives the RANKING; total is
    the cash actually paid and drives the DISPLAY and the size FLOORS. See the
    module docstring.
    """
    K = pd.to_numeric(df[f"{side}_strike_OI{rank}"], errors="coerce")
    OI = pd.to_numeric(df[f"{side}_OI_OI{rank}"], errors="coerce").fillna(0.0)
    P = pd.to_numeric(df[f"{side}_premium_OI{rank}"], errors="coerce").fillna(0.0)

    last = np.where(OI > 0, P / (OI * 100.0), 0.0)
    intrinsic = np.maximum(0.0, (spot - K) if side == "call" else (K - spot)).fillna(0.0)
    extrinsic = np.maximum(0.0, last - intrinsic) * OI * 100.0
    return (K, OI,
            pd.Series(extrinsic, index=df.index),
            pd.Series(np.asarray(P, dtype=float), index=df.index))


def load_nodes(pick: str = "geo") -> pd.DataFrame:
    """
    Best call/put node per (ticker, expiration), ranked.

    pick="geo" is the default balanced-pair picker; pick="sum" is the lean
    picker (see LEAN in the module docstring). Each is cached separately.

    Thin wrapper over the cached scan. The 9-pairing sweep runs over every row
    in the snapshot, and the filter callback now has fifteen Inputs - without
    this, every keystroke in any filter box re-read the whole database and
    redid the whole scan. Keyed on (path, mtime) so a fresh ingest invalidates
    it automatically.
    """
    try:
        db_path = get_latest_db()
    except FileNotFoundError as e:
        logger.warning(str(e))
        return pd.DataFrame()
    try:
        mtime = db_path.stat().st_mtime
    except OSError:
        mtime = 0.0
    # .copy() so a caller that mutates its result cannot poison the cache.
    return _scan_nodes(str(db_path), mtime, pick).copy()


@lru_cache(maxsize=4)
def _scan_nodes(db_path: str, _mtime: float, pick: str = "geo") -> pd.DataFrame:
    cols = ["ticker", "expiration_date", "sector", "industry", "spot_price",
            "call_OI_sum", "put_OI_sum",
            "otm_call_premium_total", "otm_put_premium_total"]
    for s in ("call", "put"):
        for r in RANKS:
            cols += [f"{s}_strike_OI{r}", f"{s}_OI_OI{r}", f"{s}_premium_OI{r}"]

    try:
        with sqlite3.connect(str(db_path)) as conn:
            have = _available_columns(conn, "option_chain")
            chain_cols = [c for c in CHAIN_PREM_COLS if c in have]
            df = pd.read_sql_query(
                f"SELECT {', '.join(cols + chain_cols)} FROM option_chain", conn
            )
            # REMOVED: a second query against market_structure_report joined on
            # (ticker, expiration_date) purely to bring in days_to_expiry --
            # which was then never read, because dte is computed from the
            # expiration string two lines below. market_structure_report also
            # only covers chains that passed its own OTM filter, so it could
            # not have populated every row anyway. Dropping it removes a query
            # and a join per scan.
    except Exception as e:
        logger.error(f"Node scan query failed: {e}")
        return pd.DataFrame()

    if df.empty:
        return df

    exp = pd.to_datetime(df["expiration_date"], errors="coerce")
    df["dte"] = (exp - pd.Timestamp.now().normalize()).dt.days
    df = df[df["dte"].notna()]
    exp = exp.loc[df.index]

    # Expiry month, for the month selector. Sort key is YYYY-MM (chronological
    # as a plain string); the label is what the dropdown shows.
    df["exp_month"] = exp.dt.strftime("%Y-%m")
    df["exp_month_label"] = exp.dt.strftime("%b %Y")

    spot = pd.to_numeric(df["spot_price"], errors="coerce")
    df["chain_oi"] = (
        pd.to_numeric(df["call_OI_sum"], errors="coerce").fillna(0)
        + pd.to_numeric(df["put_OI_sum"], errors="coerce").fillna(0)
    )

    legs = {(s, r): _leg(df, s, r, spot) for s in ("call", "put") for r in RANKS}

    # ── Evaluate all 9 pairings, keep the best ───────────────────────────────
    n = len(df)
    best = {k: np.zeros(n) for k in
            ("Kc", "Kp", "Ec", "Ep", "Gc", "Gp",
             "OIc", "OIp", "gap", "strength", "node")}
    best_fit = np.full(n, -1.0)

    for rc in RANKS:
        Kc, OIc, Ec, Gc = legs[("call", rc)]
        for rp in RANKS:
            Kp, OIp, Ep, Gp = legs[("put", rp)]

            # The pairing is chosen on EXTRINSIC, always, whatever basis the
            # sidebar is set to. Choosing on total premium would hand the slot
            # to whichever put is deepest in the money, since intrinsic alone
            # outweighs any realistic extrinsic leg.
            usable = (Kc > 0) & (Kp > 0) & (Ec > 0) & (Ep > 0) & (spot > 0)
            gap = ((Kc - Kp).abs() / spot).fillna(np.inf)
            # geo: rewards balanced legs (default). sum: lets the dominant leg
            # lead, for the lean filter - see LEAN in the module docstring.
            strength = np.sqrt(Ec * Ep) if pick == "geo" else (Ec + Ep)
            tight = np.exp(-((gap / GAP_SIGMA) ** 2))
            fit = np.where(usable, strength * tight, 0.0)

            take = fit > best_fit
            denom = (OIc + OIp).replace(0, np.nan)
            node = ((Kc * OIc + Kp * OIp) / denom).fillna(0.0)

            for key, val in (("Kc", Kc), ("Kp", Kp), ("Ec", Ec), ("Ep", Ep),
                             ("Gc", Gc), ("Gp", Gp),
                             ("OIc", OIc), ("OIp", OIp), ("gap", gap),
                             ("strength", strength), ("node", node)):
                best[key] = np.where(take, np.nan_to_num(np.asarray(val, dtype=float)), best[key])
            best_fit = np.where(take, fit, best_fit)

    for key, val in best.items():
        df[key] = val

    df = df[df["strength"] > 0].copy()
    if df.empty:
        return df

    spot = pd.to_numeric(df["spot_price"], errors="coerce")

    df["gap_pct"] = (df["gap"] * 100).round(2)
    df["tight"] = np.exp(-((df["gap"] / GAP_SIGMA) ** 2))
    df["dist_pct"] = ((df["node"] / spot - 1.0) * 100).round(1)
    df["balance"] = (
        np.minimum(df["Ec"], df["Ep"]) / np.maximum(df["Ec"], df["Ep"])
    ).round(2)
    df["conc_pct"] = (
        (df["OIc"] + df["OIp"]) / df["chain_oi"].replace(0, np.nan) * 100
    ).fillna(0.0).round(1)

    # Lean, in contracts, signed: +r = calls r:1, -r = puts r:1, 1.0 = even.
    ratio = df["OIc"] / df["OIp"].replace(0, np.nan)
    df["lean"] = np.where(ratio >= 1, ratio, -1.0 / ratio)
    df["lean"] = pd.Series(df["lean"], index=df.index).replace(
        [np.inf, -np.inf], np.nan).fillna(0.0).round(1)

    # ── Node dollars, and the node's share of the chain's premium ────────────
    # node_prem  : total EXTRINSIC dollars sitting at the node, both legs.
    # min_leg    : the weaker leg. This is what the size floor tests, rather
    #              than a balance ratio -- a $5M / $300K node is a real and
    #              interesting structure, and a ratio filter throws it away.
    #              (On the Sep-18 snapshot, all 47 such rows failed a
    #              balance >= 0.25 test.) Balance survives as a display
    #              column so the shape is still visible.
    df["node_prem"] = (df["Ec"] + df["Ep"]).round(0)
    df["min_leg"] = np.minimum(df["Ec"], df["Ep"]).round(0)

    # TOTAL-premium twins of the two columns above: the cash actually paid for
    # the legs, intrinsic included. These exist because the extrinsic weaker
    # leg answers "is there real money on both sides?" WRONGLY for an ITM leg.
    # VKTX 2027-12-17 is the case that forced it: 521 contracts of $60 put
    # against spot $28.74 cost $1,737,535, of which only $108,889 is time
    # value. The $250K floor saw $108,889 and dropped a $7.3M node. The deeper
    # the leg sits, the harder extrinsic understates it -- so the floor was
    # biased against exactly the nodes spot has run away from, which are the
    # ones worth finding.
    df["node_prem_tot"] = (df["Gc"] + df["Gp"]).round(0)
    df["min_leg_tot"] = np.minimum(df["Gc"], df["Gp"]).round(0)
    df["call_prem_tot"] = df["Gc"].round(0)
    df["put_prem_tot"] = df["Gp"].round(0)

    otm_c = pd.to_numeric(df["otm_call_premium_total"], errors="coerce").fillna(0)
    otm_p = pd.to_numeric(df["otm_put_premium_total"], errors="coerce").fillna(0)

    # Denominator: whole-chain OI premium when the snapshot has it, otherwise
    # the OTM totals.
    #
    # NOTE ON UNITS. The numerator is extrinsic-only; call_chain_oi_premium is
    # gross (it includes intrinsic). The share is therefore CONSERVATIVE --
    # chains carrying a lot of ITM value score lower than they "should". That
    # bias runs in the direction we want, since ITM-heavy chains are exactly
    # what this page is built not to reward. The OTM-totals fallback has the
    # opposite problem: an ITM node leg contributes to the numerator but not
    # to the denominator, so the ratio can blow past 100% (9.8% of rows on the
    # Sep-18 snapshot, one as high as 490,914%). Both are clipped at 100.
    if all(c in df.columns for c in CHAIN_PREM_COLS):
        chain_prem = (
            pd.to_numeric(df["call_chain_oi_premium"], errors="coerce").fillna(0)
            + pd.to_numeric(df["put_chain_oi_premium"], errors="coerce").fillna(0)
        )
        df["_prem_basis"] = "chain"
    else:
        chain_prem = otm_c + otm_p
        df["_prem_basis"] = "otm"

    df["chain_prem"] = chain_prem.round(0)
    df["prem_share_pct"] = (
        (df["node_prem"] / chain_prem.replace(0, np.nan)) * 100
    ).fillna(0.0).clip(upper=100.0).round(1)

    # Total-basis share. On the "chain" denominator this one is actually the
    # apples-to-apples ratio -- gross over gross -- so it does NOT carry the
    # conservative bias described just above.
    df["prem_share_tot_pct"] = (
        (df["node_prem_tot"] / chain_prem.replace(0, np.nan)) * 100
    ).fillna(0.0).clip(upper=100.0).round(1)

    # ── Score ────────────────────────────────────────────────────────────────
    # Absolute node dollars x tightness x share of the chain's premium.
    # Dollars carry the "bigger is better" preference; share isolates the
    # outliers where the node genuinely dominates its own chain rather than
    # simply belonging to a large one.
    df["score_blend"] = df["node_prem"] * df["tight"] * (df["prem_share_pct"] / 100.0)
    df["score_dollars"] = df["node_prem"] * df["tight"]
    df["score_share"] = df["prem_share_pct"] * df["tight"]
    # Opt-in only. The one score built on TOTAL dollars, so that picking it
    # alongside the Total basis sorts on the same figure the Node $ column is
    # showing. Tightness still multiplies in, exactly as it does for
    # score_dollars, so order is not strictly monotonic in Node $ -- META
    # 2028-01-21 at $452M sits below TSLA at $335M because its legs are 20
    # apart (2.99% of spot, tightness 0.37). Not a default, and deliberately
    # not reachable from the blend: on the Sep-18 snapshot a total-ranked top
    # 25 is a median 76% intrinsic, i.e. deep-ITM puts with no gamma and
    # trivial call sides.
    df["score_dollars_tot"] = df["node_prem_tot"] * df["tight"]
    df["score"] = df["score_blend"]

    df["direction"] = np.where(
        df["dist_pct"] > 0, "ABOVE",
        np.where(df["dist_pct"] < 0, "BELOW", "AT"),
    )

    # Context only: the old v2 whole-chain OTM skew, so the previous read
    # stays visible next to the new one.
    df["skew_pct"] = (
        (otm_c - otm_p).abs() / (otm_c + otm_p).replace(0, np.nan) * 100
    ).fillna(0.0).round(1)
    df["skew_side"] = np.where(otm_c > otm_p, "CALL",
                               np.where(otm_p > otm_c, "PUT", "BAL"))

    df["call_prem"] = df["Ec"].round(0)
    df["put_prem"] = df["Ep"].round(0)
    df["call_strike"] = df["Kc"]
    df["put_strike"] = df["Kp"]
    df["node_strike"] = df["node"].round(2)
    df["spot"] = spot.round(2)

    return df.sort_values("score", ascending=False).reset_index(drop=True)


def month_options(df: pd.DataFrame) -> list[dict]:
    """
    Expiry months present in the snapshot, chronological, with node counts.

    Counts are of SCORED nodes, before the sidebar filters -- so they describe
    where positioning sits across the curve rather than how many rows the
    current filter happens to return. A month showing a large count can still
    come back empty once the dollar floors and distance band are applied.
    """
    if df.empty or "exp_month" not in df.columns:
        return []
    counts = (df.groupby(["exp_month", "exp_month_label"])
                .size().reset_index(name="n")
                .sort_values("exp_month"))
    return [
        {"label": f"{r.exp_month_label}  ({r.n:,})", "value": r.exp_month}
        for r in counts.itertuples()
    ]


def filter_nodes(df, direction, min_dist, max_dist, max_gap,
                 min_leg_k, min_node_k, min_share, min_dte, max_dte,
                 rank_by="blend", months=None, basis="total",
                 lean_side="off", min_lean=None, view=True):
    """
    Every filter is an explicit control - nothing is hidden in the score.

    Two kinds of filter live here:
      NODE filters  what counts as a node at all - DTE / months, chain OI,
                    strike gap, the dollar floors, share of chain.
      VIEW filters  which nodes you want to look at right now - direction,
                    distance from spot, lean side.
    view=False applies only the node filters. The ticker search and the C/P
    tally use that, so picking "Call-heavy" or "Above spot" can never hide a
    ticker's put-heavy or below-spot nodes from them.

    Size is enforced as two dollar floors rather than a balance ratio:
      min_leg_k   the WEAKER leg, in thousands. Keeps both sides real.
      min_node_k  the two legs combined, in thousands. Keeps the node big.
    A $5M / $300K node passes both at the defaults; a balance ratio would
    have rejected it.

    `basis` picks the dollars those floors measure, "total" or "extrinsic".
    It does NOT touch the sort - every score stays on extrinsic.
    """
    if df.empty:
        return df
    out = df

    # Month selection runs FIRST and is independent of the DTE band. Picking
    # "Jan 2027" while the DTE range still reads 30-900 would otherwise clip
    # the month silently from either end, which is the opposite of what a
    # month selector is for.
    if months:
        if isinstance(months, str):
            months = [months]
        out = out[out["exp_month"].isin(months)]
    else:
        out = out[out["dte"] >= (min_dte or 0)]
        if max_dte:
            out = out[out["dte"] <= max_dte]
    out = out[out["chain_oi"] >= MIN_CHAIN_OI]
    if view:
        if direction == "ABOVE":
            out = out[out["dist_pct"] > 0]
        elif direction == "BELOW":
            out = out[out["dist_pct"] < 0]
        if min_dist is not None:
            out = out[out["dist_pct"].abs() >= min_dist]
        if max_dist is not None:
            out = out[out["dist_pct"].abs() <= max_dist]
    if max_gap is not None:
        out = out[out["gap_pct"] <= max_gap]
    # Which dollar basis the three size floors test. The RANKING is untouched
    # by this -- see the note under the score block.
    tot = (basis == "total")
    leg_col = "min_leg_tot" if tot else "min_leg"
    node_col = "node_prem_tot" if tot else "node_prem"
    share_col = "prem_share_tot_pct" if tot else "prem_share_pct"

    if min_leg_k:
        out = out[out[leg_col] >= float(min_leg_k) * 1_000]
    if min_node_k:
        out = out[out[node_col] >= float(min_node_k) * 1_000]
    if min_share:
        out = out[out[share_col] >= min_share]

    # Lean, in contracts. "off" leaves every node in. min_lean is the r in r:1.
    if view and lean_side and lean_side != "off":
        r = max(float(min_lean or 1.0), 1.0)
        if lean_side == "call":
            out = out[out["lean"] >= r]
        elif lean_side == "put":
            out = out[out["lean"] <= -r]
        else:  # "either"
            out = out[out["lean"].abs() >= r]

    key = {"blend": "score_blend",
           "dollars": "score_dollars",
           "share": "score_share",
           "dollars_tot": "score_dollars_tot"}.get(rank_by, "score_blend")
    return out.sort_values(key, ascending=False)


_TICKER_RE = re.compile(r"^[A-Z]{1,5}$")


def _parse_tickers(raw) -> list[str]:
    """'TSM, smh  nvda' -> ['TSM', 'SMH', 'NVDA']. Same rules as the Home page."""
    out = []
    for t in re.split(r"[,\s]+", str(raw or "").upper()):
        if _TICKER_RE.match(t) and t not in out:
            out.append(t)
    return out


def ticker_tally(nodes: pd.DataFrame, min_lean) -> pd.Series:
    """
    Per ticker: how many call-heavy and put-heavy nodes it has, as "2C 1P".

    `nodes` should already have only the NODE filters applied (view=False),
    so the tally covers every expiry regardless of the view filters. A node
    counts as heavy at the same r:1 the Lean box is set to.
    """
    if nodes.empty:
        return pd.Series(dtype=str)
    r = max(float(min_lean or 1.0), 1.0)
    g = nodes.groupby("ticker")["lean"]
    c = g.apply(lambda s: int((s >= r).sum()))
    p = g.apply(lambda s: int((s <= -r).sum()))
    return pd.Series(
        [f"{ci}C {pi}P" if (ci or pi) else "-" for ci, pi in zip(c, p)],
        index=c.index,
    )


# Columns hidden in the normal view, and in ticker-search view (where expiry
# and strike are what tell one node from another).
HIDDEN_DEFAULT = [
    "expiration_date", "dte", "spot", "call_strike", "put_strike",
    "node_strike", "dist_pct", "gap_pct", "balance", "conc_pct",
    "chain_prem", "prem_share_pct", "skew_pct",
    # Numbers behind the compact Call $ / Put $ text, plus Node $ and C/P,
    # kept in the data (styles and sorting use them) but not shown.
    "call_prem", "put_prem", "node_prem", "tally",
]
HIDDEN_SEARCH = [c for c in HIDDEN_DEFAULT
                 if c not in ("expiration_date", "node_strike")]

_TABLE_PANEL = {"padding": "10px", "marginRight": "12px"}
TABLE_PANEL_DEFAULT = {**_TABLE_PANEL, "width": "420px", "minWidth": "420px"}
TABLE_PANEL_SEARCH = {**_TABLE_PANEL, "width": "560px", "minWidth": "560px"}


# ══════
# LAYOUT
# ══════

_LABEL = {"fontSize": px(Fonts.CONTROL), "color": ThemeColors.TEXT_PRIMARY,
          "marginBottom": "3px", "display": "block"}
_NUM = {"width": "100%", "padding": "4px 6px", "fontSize": px(Fonts.CONTROL),
        "borderRadius": "4px", "border": f"1px solid {ThemeColors.INPUT_BORDER}",
        "backgroundColor": ThemeColors.INPUT_BG, "color": ThemeColors.INPUT_TEXT, "marginBottom": "8px"}

layout = html.Div([
    html.P(
        "The 'Nodes' view allows the user to view a ranked list of tickers that "
        "contain an unusual option pairing, suggesting a bullish or bearish skew "
        "in future price action",
        style={"fontSize": px(Fonts.HINT), "fontStyle": "italic",
               "textAlign": "center", "marginBottom": "8px",
               "color": ThemeColors.TEXT_PRIMARY},
    ),
    html.Div([
        html.Div([

            # ── LEFT SIDEBAR ─────────────────────────────────────────────────
            html.Div([
                html.H3("Node Filters", style={
                    "color": ThemeColors.TEXT_PRIMARY, "fontSize": px(Fonts.PANEL_TITLE),
                    "marginBottom": "10px", "textAlign": "center"}),

                # Expiry month. Options are filled by the callback below from
                # whatever months the snapshot actually contains, so the list
                # moves forward on its own as expiries roll off. Multi-select:
                # leave it empty for every month, or pick two or three to
                # compare how positioning is distributed across the curve.
                # Ticker search. Filled in: shows EVERY node for those tickers
                # across all expiries - the lean side, direction and distance
                # filters step aside so nothing for that name is hidden. The
                # node filters (gap, floors, DTE) still apply. Clear it to go
                # back to the ranked list.
                html.Label("Ticker search", style=_LABEL),
                dcc.Input(id="msv2-ticker", type="text", value="",
                          placeholder="TSM, SMH ...", debounce=True,
                          style={**_NUM, "textTransform": "uppercase"}),

                html.Label("Expiry month", style=_LABEL),
                dcc.Dropdown(
                    id="msv2-month",
                    options=[], value=[], multi=True,
                    placeholder="All months",
                    style={"width": "100%", "fontSize": px(Fonts.CONTROL),
                           "color": ThemeColors.DROPDOWN_INLINE_TEXT, "marginBottom": "8px"},
                ),

                html.Label("Node vs spot", style=_LABEL),
                dcc.Dropdown(
                    id="msv2-direction",
                    options=[
                        {"label": "Above spot", "value": "ABOVE"},
                        {"label": "Below spot", "value": "BELOW"},
                        {"label": "Either", "value": "ANY"},
                    ],
                    value="ABOVE", clearable=False,
                    style={"width": "100%", "fontSize": px(Fonts.CONTROL),
                           "color": ThemeColors.DROPDOWN_INLINE_TEXT, "marginBottom": "8px"},
                ),

                html.Label("Distance from spot %", style=_LABEL),
                html.Div([
                    dcc.Input(id="msv2-min-dist", type="number", value=10,
                              min=0, step=5, debounce=True,
                              style={**_NUM, "width": "48%", "marginRight": "4%"}),
                    dcc.Input(id="msv2-max-dist", type="number", value=120,
                              min=0, step=10, debounce=True,
                              style={**_NUM, "width": "48%"}),
                ], style={"display": "flex"}),

                html.Label("Max strike gap % of spot", style=_LABEL),
                dcc.Input(id="msv2-max-gap", type="number", value=3.0,
                          min=0, step=0.5, debounce=True, style=_NUM),

                html.Label("Leg $ basis", style=_LABEL),
                dcc.RadioItems(
                    id="msv2-basis",
                    options=[
                        {"label": " Total", "value": "total"},
                        {"label": " Extrinsic", "value": "extrinsic"},
                    ],
                    value="total",
                    inline=True,
                    inputStyle={"marginRight": "3px"},
                    labelStyle={"marginRight": "10px", "fontSize": px(Fonts.CONTROL),
                                "color": ThemeColors.TEXT_PRIMARY},
                    style={"marginBottom": "8px"},
                ),

                # Lean: one side outweighs the other, in contracts. Turning it
                # on also switches to the lean picker - see the docstring.
                html.Label("Lean (contracts)", style=_LABEL),
                html.Div([
                    html.Div(
                        dcc.Dropdown(
                            id="msv2-lean",
                            options=[
                                {"label": "Off", "value": "off"},
                                {"label": "Call-heavy", "value": "call"},
                                {"label": "Put-heavy", "value": "put"},
                                {"label": "Either", "value": "either"},
                            ],
                            value="off", clearable=False,
                            style={"width": "100%", "fontSize": px(Fonts.CONTROL),
                                   "color": ThemeColors.DROPDOWN_INLINE_TEXT},
                        ),
                        style={"width": "62%", "marginRight": "4%"},
                    ),
                    # Minimum ratio, the r in r:1. step=0.5 from min=1 means
                    # 1, 1.5, 2, 2.5 ... are all valid, so no red border.
                    dcc.Input(id="msv2-min-lean", type="number", value=3,
                              min=1, step=0.5, debounce=True,
                              placeholder="x:1",
                              style={**_NUM, "width": "34%"}),
                ], style={"display": "flex", "alignItems": "flex-start"}),

                # Hidden from view. Still here, at these defaults, because the
                # node callback reads them. Delete the display:none to show again.
                html.Div([
                html.Label("Min weaker leg ($K)", style=_LABEL),
                dcc.Input(id="msv2-min-leg", type="number", value=250,
                          min=0, step=50, debounce=True, style=_NUM),

                html.Label("Min node total ($K)", style=_LABEL),
                dcc.Input(id="msv2-min-node", type="number", value=2000,
                          min=0, step=500, debounce=True, style=_NUM),

                html.Label("Min share of chain %", style=_LABEL),
                dcc.Input(id="msv2-min-share", type="number", value=0,
                          min=0, max=100, step=5, debounce=True, style=_NUM),

                html.Label("Rank by", style=_LABEL),
                dcc.Dropdown(
                    id="msv2-rank-by",
                    options=[
                        {"label": "Blended", "value": "blend"},
                        {"label": "Node premium $", "value": "dollars"},
                        {"label": "Node premium $ (total)", "value": "dollars_tot"},
                        {"label": "Share of chain %", "value": "share"},
                    ],
                    value="blend", clearable=False,
                    style={"width": "100%", "fontSize": px(Fonts.CONTROL),
                           "color": ThemeColors.DROPDOWN_INLINE_TEXT, "marginBottom": "8px"},
                ),

                html.Label("DTE range", style=_LABEL),
                html.Div([
                    dcc.Input(id="msv2-min-dte", type="number", value=MIN_DTE,
                              min=0, step=5, debounce=True,
                              style={**_NUM, "width": "48%", "marginRight": "4%"}),
                    dcc.Input(id="msv2-max-dte", type="number", value=900,
                              min=0, step=30, debounce=True,
                              style={**_NUM, "width": "48%"}),
                ], style={"display": "flex"}),
                ], style={"display": "none"}),

                html.Label("Preview", style=_LABEL),
                dbc.ButtonGroup([
                    dbc.Button("OI", id="msv2-btn-oi-view", color="secondary",
                               size="sm", style={"width": "50%"}),
                    dbc.Button("Premium", id="msv2-btn-premium-view",
                               color="primary", size="sm", style={"width": "50%"}),
                ], size="sm", style={"width": "100%", "marginBottom": "10px"}),

            ], className="panel", style={
                "width": "170px", "minWidth": "170px",
                "padding": "10px", "marginRight": "12px"}),

            # ── RIGHT CONTENT ────────────────────────────────────────────────
            html.Div([
                html.Div([

                    html.Div([
                        html.H3("Strike Nodes", style={
                            "textAlign": "center",
                            "color": ThemeColors.TEXT_PRIMARY,
                            "marginBottom": "8px", "fontSize": px(Fonts.SECTION_TITLE)}),

                        dash_table.DataTable(
                            id="msv2-table",
                            columns=[
                                {"name": "Ticker", "id": "ticker"},
                                {"name": "Expiry", "id": "expiration_date"},
                                {"name": "DTE", "id": "dte", "type": "numeric"},
                                {"name": "Spot", "id": "spot",
                                 "type": "numeric", "format": F2},
                                {"name": "Call K", "id": "call_strike",
                                 "type": "numeric", "format": F2},
                                {"name": "Put K", "id": "put_strike",
                                 "type": "numeric", "format": F2},
                                {"name": "Node", "id": "node_strike",
                                 "type": "numeric", "format": F2},
                                {"name": "Dist%", "id": "dist_pct",
                                 "type": "numeric", "format": F1},
                                {"name": "Gap%", "id": "gap_pct",
                                 "type": "numeric", "format": F2},
                                {"name": "Bal", "id": "balance",
                                 "type": "numeric", "format": F2},
                                {"name": "Conc%", "id": "conc_pct",
                                 "type": "numeric", "format": F1},
                                {"name": "Call $", "id": "call_prem_fmt"},
                                {"name": "Put $", "id": "put_prem_fmt"},
                                # Numbers behind Call $ / Put $ (hidden)
                                {"name": "Call $ (raw)", "id": "call_prem",
                                 "type": "numeric", "format": MONEY_FMT},
                                {"name": "Put $ (raw)", "id": "put_prem",
                                 "type": "numeric", "format": MONEY_FMT},
                                {"name": "Node $", "id": "node_prem",
                                 "type": "numeric", "format": MONEY_FMT},
                                # + calls r:1, - puts r:1, in contracts
                                {"name": "Lean", "id": "lean",
                                 "type": "numeric", "format": F1},
                                # This ticker's call-heavy / put-heavy node
                                # count across ALL its expiries, e.g. "1C 2P"
                                {"name": "C/P", "id": "tally"},
                                {"name": "Chain $", "id": "chain_prem",
                                 "type": "numeric", "format": MONEY_FMT},
                                {"name": "Share%", "id": "prem_share_pct",
                                 "type": "numeric", "format": F1},
                                {"name": "Skew%", "id": "skew_pct",
                                 "type": "numeric", "format": F1},
                            ],
                            # Visible to the end user: Ticker, Call $, Put $,
                            # Node $. Everything else is still computed, still
                            # present in the row, and still usable by
                            # style_data_conditional and by the preview
                            # callback (which reads expiration_date and
                            # dist_pct off the hidden fields) - it is only
                            # hidden from the rendered table. Edit
                            # HIDDEN_DEFAULT (top of file) to change which
                            # columns show; ticker search swaps in
                            # HIDDEN_SEARCH, which adds Expiry and Node.
                            hidden_columns=HIDDEN_DEFAULT,
                            data=[],
                            page_size=25,
                            # Sorted in the callback, so Call $ / Put $ sort by
                            # value, not as text.
                            sort_action="custom",
                            sort_by=[],
                            sort_mode="single",
                            style_table={**TABLE_STYLE_TABLE, "fontSize": px(Fonts.NODES_CELL),
                                         "width": "100%", "overflowX": "auto"},
                            style_cell={
                                **TABLE_STYLE_CELL, "fontSize": px(Fonts.NODES_CELL),
                                "padding": "3px 5px", "textAlign": "center",
                                "height": "26px", "lineHeight": "1.2",
                                "color": ThemeColors.TEXT_ON_DARK, "backgroundColor": "transparent"},
                            style_cell_conditional=[
                                {"if": {"column_id": "ticker"}, "width": "52px"},
                                {"if": {"column_id": "dte"}, "width": "40px"},
                                {"if": {"column_id": "gap_pct"}, "width": "44px"},
                                {"if": {"column_id": "balance"}, "width": "40px"},
                            ],
                            style_header={
                                **TABLE_STYLE_HEADER, "fontSize": px(Fonts.NODES_HEADER),
                                "padding": "4px 5px", "height": "24px",
                                "fontWeight": "bold", "color": ThemeColors.TEXT_ON_DARK},
                            style_data_conditional=[
                                {"if": {"state": "active"},
                                 "border": f"1px solid {ThemeColors.SELECTION}", "outline": "none",
                                 "backgroundColor": "transparent"},
                                {"if": {"state": "selected"},
                                 "border": f"1px solid {ThemeColors.SELECTION}", "outline": "none",
                                 "backgroundColor": "transparent"},

                                # Same strike on both sides -- the cleanest case
                                {"if": {"filter_query": "{gap_pct} = 0",
                                        "column_id": "gap_pct"},
                                 "color": ThemeColors.HIGHLIGHT, "fontWeight": "bold"},

                                # Node above spot reads as an upside target
                                {"if": {"filter_query": "{dist_pct} > 0",
                                        "column_id": "dist_pct"},
                                 "color": ThemeColors.BULL_TEXT, "fontWeight": "bold"},
                                {"if": {"filter_query": "{dist_pct} < 0",
                                        "column_id": "dist_pct"},
                                 "color": ThemeColors.BEAR_TEXT, "fontWeight": "bold"},

                                # Genuinely two-sided, not one leg carrying it
                                {"if": {"filter_query": "{balance} >= 0.6",
                                        "column_id": "balance"},
                                 "color": ThemeColors.BULL_TEXT, "fontWeight": "bold"},

                                # The node dominates its own chain
                                {"if": {"filter_query": "{conc_pct} >= 30",
                                        "column_id": "conc_pct"},
                                 "color": ThemeColors.HIGHLIGHT, "fontWeight": "bold"},

                                {"if": {"column_id": "call_prem_fmt"}, "color": ThemeColors.BULL_TEXT},
                                {"if": {"column_id": "put_prem_fmt"}, "color": ThemeColors.BEAR_TEXT},

                                # Both legs clear $1M -- the stated bar
                                {"if": {"filter_query": "{call_prem} >= 1000000",
                                        "column_id": "call_prem_fmt"},
                                 "fontWeight": "bold"},
                                {"if": {"filter_query": "{put_prem} >= 1000000",
                                        "column_id": "put_prem_fmt"},
                                 "fontWeight": "bold"},

                                # Node is a large share of everything on the chain
                                {"if": {"filter_query": "{prem_share_pct} >= 40",
                                        "column_id": "prem_share_pct"},
                                 "color": ThemeColors.HIGHLIGHT, "fontWeight": "bold"},
                                {"if": {"filter_query": "{node_prem} >= 10000000",
                                        "column_id": "node_prem"},
                                 "color": ThemeColors.HIGHLIGHT, "fontWeight": "bold"},

                                # Lean: green = call-heavy, pink = put-heavy,
                                # bold once it reaches 3:1
                                {"if": {"filter_query": "{lean} > 1",
                                        "column_id": "lean"},
                                 "color": ThemeColors.BULL_TEXT},
                                {"if": {"filter_query": "{lean} < -1",
                                        "column_id": "lean"},
                                 "color": ThemeColors.BEAR_TEXT},
                                {"if": {"filter_query": "{lean} >= 3 || {lean} <= -3",
                                        "column_id": "lean"},
                                 "fontWeight": "bold"},
                            ],
                        )
                    # Width comes from TABLE_PANEL_DEFAULT / _SEARCH at the top
                    # of the file; the callback widens it while a ticker search
                    # is showing the extra Expiry and Node columns. The preview
                    # graph is flex:1 and takes whatever is left.
                    ], id="msv2-table-panel", className="panel",
                       style=TABLE_PANEL_DEFAULT),

                    html.Div([
                        html.H3("Preview", style={
                            "textAlign": "center",
                            "color": ThemeColors.TEXT_PRIMARY,
                            "marginBottom": "10px", "fontSize": px(Fonts.SECTION_TITLE)}),
                        dcc.Graph(
                            id="msv2-preview-graph",
                            figure=fit_to_container(placeholder_fig("Select a ticker on the left")),
                            config={"displayModeBar": False},
                            # Width fills the panel; height stays the usual chart height.
                            style={"width": "100%", "height": px(GRAPH_HEIGHT)},
                        ),
                    ], className="panel", style={
                        "flex": "1", "minWidth": "0", "paddingLeft": "15px"}),

                ], style={"display": "flex", "flexDirection": "row",
                          "alignItems": "flex-start"}),
            ], style={"flex": "1"}),
        ], style={"display": "flex", "alignItems": "flex-start"}),
    ]),
], style={"padding": "15px"})


# ══════════
# CALLBACKS
# ══════════

@dash.callback(
    Output("msv2-table", "data"),
    # Outputting `options` while taking `value` as an Input is safe -- they are
    # different properties, so there is no cycle. This is what populates the
    # month list on first page load without turning `layout` into a function.
    Output("msv2-month", "options"),
    # Only changed when the ticker search box itself changes, so a column you
    # toggled by hand survives ordinary filter changes.
    Output("msv2-table", "hidden_columns"),
    Output("msv2-table-panel", "style"),
    Input("msv2-direction", "value"),
    Input("msv2-min-dist", "value"),
    Input("msv2-max-dist", "value"),
    Input("msv2-max-gap", "value"),
    Input("msv2-min-leg", "value"),
    Input("msv2-min-node", "value"),
    Input("msv2-min-share", "value"),
    Input("msv2-rank-by", "value"),
    Input("msv2-min-dte", "value"),
    Input("msv2-max-dte", "value"),
    Input("msv2-month", "value"),
    Input("msv2-basis", "value"),
    Input("msv2-lean", "value"),
    Input("msv2-min-lean", "value"),
    Input("msv2-ticker", "value"),
    Input("msv2-table", "sort_by"),
)
def update_nodes(direction, min_dist, max_dist, max_gap,
                 min_leg_k, min_node_k, min_share, rank_by, min_dte, max_dte,
                 months, basis, lean_side, min_lean, ticker_query, sort_by):
    lean_on = bool(lean_side) and lean_side != "off"
    tickers = _parse_tickers(ticker_query)
    searching = bool(tickers)

    # Column layout follows the search box, and only the search box.
    if dash.callback_context.triggered_id == "msv2-ticker":
        hidden = HIDDEN_SEARCH if searching else HIDDEN_DEFAULT
        panel = TABLE_PANEL_SEARCH if searching else TABLE_PANEL_DEFAULT
    else:
        hidden = panel = no_update

    # Search and the C/P tally always use the lean picker: both are about
    # finding lopsided nodes, and the balanced picker can hide those.
    df = load_nodes(pick="sum" if (lean_on or searching) else "geo")
    if df.empty:
        return [], [], hidden, panel

    opts = month_options(df)
    node_args = (direction, min_dist, max_dist, max_gap,
                 min_leg_k, min_node_k, min_share, min_dte, max_dte)
    if searching:
        out = filter_nodes(df, *node_args, rank_by=rank_by, months=months,
                           basis=basis, view=False)
        out = out[out["ticker"].isin(tickers)]
        # Ticker order as typed, then chronological - reads as a term structure.
        out = out.assign(_t=out["ticker"].map({t: i for i, t in enumerate(tickers)}))
        out = out.sort_values(["_t", "expiration_date"]).drop(columns="_t")
    else:
        out = filter_nodes(df, *node_args, rank_by=rank_by, months=months,
                           basis=basis, lean_side=lean_side, min_lean=min_lean)

    # C/P tally: every expiry for each ticker on screen, node filters only.
    sum_df = df if (lean_on or searching) else load_nodes(pick="sum")
    tally = ticker_tally(
        filter_nodes(sum_df, *node_args, rank_by=rank_by, months=months,
                     basis=basis, view=False),
        min_lean if min_lean else 3,
    )

    if out.empty:
        return [], opts, hidden, panel

    out = out.head(200)
    out = out.assign(tally=out["ticker"].map(tally).fillna("-"))
    if basis == "total":
        # Swap the TOTAL figures into the existing column ids rather than
        # adding four more columns. Keeps every conditional style, the
        # hidden-columns list and the preview callback working untouched.
        out = out.assign(
            call_prem=out["call_prem_tot"],
            put_prem=out["put_prem_tot"],
            node_prem=out["node_prem_tot"],
            prem_share_pct=out["prem_share_tot_pct"],
        )

    # Header-click sorting (sort_action="custom"): sort the rows here so the
    # compact $ text columns sort by their numbers. With no sort, rank order.
    if sort_by:
        col = sort_by[0]["column_id"]
        col = DISPLAY_TO_NUMERIC.get(col, col)
        if col in out.columns:
            out = out.sort_values(col, ascending=(sort_by[0]["direction"] == "asc"),
                                  kind="mergesort", na_position="last")

    out = out.assign(call_prem_fmt=out["call_prem"].map(format_money_3sig),
                     put_prem_fmt=out["put_prem"].map(format_money_3sig))
    return out.to_dict("records"), opts, hidden, panel


@dash.callback(
    Output("msv2-preview-graph", "figure"),
    Output("msv2-btn-oi-view", "color"),
    Output("msv2-btn-premium-view", "color"),
    Input("msv2-table", "active_cell"),
    Input("msv2-btn-oi-view", "n_clicks"),
    Input("msv2-btn-premium-view", "n_clicks"),
    State("msv2-table", "data"),
    State("msv2-table", "page_current"),
    State("msv2-table", "page_size"),
    prevent_initial_call=True,
)
def update_preview(active_cell, oi_clicks, premium_clicks,
                   rows, page_current, page_size):
    ctx = dash.callback_context
    view_mode = "premium"
    if ctx.triggered:
        button_id = ctx.triggered[0]["prop_id"].split(".")[0]
        if button_id == "msv2-btn-oi-view":
            view_mode = "oi"
        elif button_id == "msv2-btn-premium-view":
            view_mode = "premium"

    oi_color = "primary" if view_mode == "oi" else "secondary"
    premium_color = "primary" if view_mode == "premium" else "secondary"

    if not active_cell or not rows:
        return (fit_to_container(placeholder_fig("Select a ticker on the left")),
                oi_color, premium_color)

    page_current = page_current or 0
    page_size = page_size or 25
    abs_idx = page_current * page_size + active_cell.get("row", 0)
    if abs_idx < 0 or abs_idx >= len(rows):
        return (fit_to_container(placeholder_fig("Select a ticker on the left")),
                oi_color, premium_color)

    row = rows[abs_idx]
    symbol = row.get("ticker")
    if not symbol:
        return (fit_to_container(placeholder_fig("Select a ticker on the left")),
                oi_color, premium_color)

    structure = "BULLISH" if (row.get("dist_pct") or 0) > 0 else "BEARISH"

    try:
        fig = make_option_chain_figure(
            symbol=symbol,
            show_unusual=True,
            highlight_expiry=row.get("expiration_date"),
            highlight_structure=structure,
            view_mode=view_mode,
        )
        fig.update_layout(uirevision=None, autosize=True)
        fig.update_xaxes(autorange=True)
        fig.update_yaxes(autorange=True)
        fig.update_layout(yaxis2=dict(autorange=True))
        return fit_to_container(fig), oi_color, premium_color
    except Exception as e:
        logger.error(f"Failed to generate node preview for {symbol}: {e}")
        return fit_to_container(placeholder_fig(f"Error loading {symbol}")), oi_color, premium_color