import os
from sqlalchemy import create_engine, MetaData, Table, Column, String, Float, Integer
from sqlalchemy.dialects.postgresql import insert as pg_insert

DB_URL = os.getenv("DB_URL", "sqlite:///./options.db")

engine = create_engine(DB_URL, echo=False)
metadata = MetaData()

# ─── option_chain (ENHANCED WITH IV) ───────────────────────────────────────
option_chain = Table(
    "option_chain", metadata,
    Column("ticker",         String,  primary_key=True, nullable=False),
    Column("expiration_date",String,  primary_key=True, nullable=False),
    Column("sector",         String),
    Column("industry",       String),
    Column("spot_price", Float),

    # OI-based (largest by Open Interest)
    Column("call_strike_OI", Float),
    Column("call_volume_OI", Integer),
    Column("call_OI_OI",     Integer),
    Column("call_iv_OI",     Float),
    Column("call_contractSymbol_OI", String),

    Column("call_strike_OI_2nd", Float),
    Column("call_volume_OI_2nd", Integer),
    Column("call_OI_OI_2nd", Integer),
    Column("call_iv_OI_2nd", Float),
    Column("call_contractSymbol_OI_2nd", String),

    Column("call_strike_OI_3rd", Float),
    Column("call_volume_OI_3rd", Integer),
    Column("call_OI_OI_3rd", Integer),
    Column("call_iv_OI_3rd", Float),
    Column("call_contractSymbol_OI_3rd", String),

    Column("put_strike_OI",  Float),
    Column("put_volume_OI",  Integer),
    Column("put_OI_OI",      Integer),
    Column("put_iv_OI",      Float),
    Column("put_contractSymbol_OI", String),

    Column("put_strike_OI_2nd", Float),
    Column("put_volume_OI_2nd", Integer),
    Column("put_OI_OI_2nd", Integer),
    Column("put_iv_OI_2nd", Float),
    Column("put_contractSymbol_OI_2nd", String),

    Column("put_strike_OI_3rd", Float),
    Column("put_volume_OI_3rd", Integer),
    Column("put_OI_OI_3rd", Integer),
    Column("put_iv_OI_3rd", Float),
    Column("put_contractSymbol_OI_3rd", String),

    # PREMIUM section
    Column("call_premium_OI",     Integer),
    Column("call_premium_OI_2nd", Integer),
    Column("call_premium_OI_3rd", Integer),
    Column("put_premium_OI",      Integer),
    Column("put_premium_OI_2nd",  Integer),
    Column("put_premium_OI_3rd",  Integer),

    # OI sums
    Column("call_OI_sum",    Integer),
    Column("put_OI_sum",     Integer),

    # Volume-based (largest by Volume)
    Column("call_strike_vol",Float),
    Column("call_volume_vol",Integer),
    Column("call_OI_vol",    Integer),
    Column("call_iv_vol",    Float),
    Column("put_strike_vol", Float),
    Column("put_volume_vol", Integer),
    Column("put_OI_vol",     Integer),
    Column("put_iv_vol",     Float),

    # Volume sums
    Column("call_vol_sum",   Float),
    Column("put_vol_sum",    Float),

    # OTM premium totals (chain-wide skew signal)
    Column("otm_call_premium_total", Integer),
    Column("otm_put_premium_total",  Integer),

    # Unusual volume flags
    Column("call_unusualness", String),
    Column("put_unusualness", String),
)

# ─── unusual_volume_report ─────────────────────────────────────────────────
unusual_vol = Table(
    "unusual_volume_report", metadata,
    Column("ticker",         String,  primary_key=True, nullable=False),
    Column("expiration_date",String,  primary_key=True, nullable=False),
    Column("side",           String,  primary_key=True, nullable=False),
    Column("sector",         String),
    Column("industry",       String),
    Column("strike",         Float),
    Column("volume",         Integer),
    Column("openInterest",   Integer),
    Column("unusualness",    String),
    Column("total_spent",    Integer),
)

# ─── market_structure_report ───────────────────────────────────────────────
market_structure = Table(
    "market_structure_report", metadata,
    Column("ticker",           String,  primary_key=True, nullable=False),
    Column("expiration_date",  String,  primary_key=True, nullable=False),
    Column("sector",           String),
    Column("industry",         String),
    Column("structure",        String),
    Column("pct_diff",         Float),
    Column("avg_oi",           Float),
    Column("days_to_expiry",   Integer),
    Column("pairedness",       Float),
    Column("final_score",      Float),
)

# ── DIFF PATCH: snapshot_diff table ────────────────────────────────────────
# Pre-computed per-run deltas written during ingest — zero cost at page load.
# Primary key: (ticker, expiration_date) — one row per expiry per run.
# Market-structure fields (score_*, structure_*, conviction_score) are only
# populated for a ticker's "top" expiry; NULL for all other expiries.
snapshot_diff = Table(
    "snapshot_diff", metadata,
    Column("ticker",           String,  primary_key=True, nullable=False),
    Column("expiration_date",  String,  primary_key=True, nullable=False),
    Column("sector",           String),
    Column("industry",         String),
    Column("days_to_expiry",   Integer),
    Column("snapshot_prev",    String),   # e.g. "options_20260330_140914.db"
    Column("snapshot_curr",    String),   # e.g. "options_20260330_170512.db"
    Column("computed_at",      String),   # ISO timestamp

    # ── Spot ──────────────────────────────────────────────────────────────
    Column("spot_prev",        Float),
    Column("spot_curr",        Float),
    Column("spot_chg_pct",     Float),    # (curr/prev - 1) * 100

    # ── Open interest (chain totals) ───────────────────────────────────────
    Column("call_oi_prev",     Integer),
    Column("call_oi_curr",     Integer),
    Column("call_oi_delta",    Integer),  # positive = OI built up
    Column("put_oi_prev",      Integer),
    Column("put_oi_curr",      Integer),
    Column("put_oi_delta",     Integer),

    # ── Volume sums (intraday flow) ────────────────────────────────────────
    Column("call_vol_delta",   Integer),  # abs delta; prev not stored (less useful)
    Column("put_vol_delta",    Integer),

    # ── Top-3 OI premium totals ────────────────────────────────────────────
    Column("call_prem_prev",   Integer),
    Column("call_prem_curr",   Integer),
    Column("call_prem_delta",  Integer),
    Column("put_prem_prev",    Integer),
    Column("put_prem_curr",    Integer),
    Column("put_prem_delta",   Integer),

    # ── OTM premium (full chain skew) ─────────────────────────────────────
    Column("otm_call_delta",   Integer),
    Column("otm_put_delta",    Integer),

    # ── Unusual flow for this expiry ───────────────────────────────────────
    Column("unusual_call_prev",  Integer),
    Column("unusual_call_curr",  Integer),
    Column("unusual_call_delta", Integer),
    Column("unusual_put_prev",   Integer),
    Column("unusual_put_curr",   Integer),
    Column("unusual_put_delta",  Integer),

    # ── Market structure (top expiry only; NULL for others) ────────────────
    Column("score_prev",         Float),
    Column("score_curr",         Float),
    Column("score_delta",        Float),
    Column("structure_prev",     String),
    Column("structure_curr",     String),
    Column("structure_flipped",  Integer),  # 1 if direction changed, else 0

    # ── Conviction signal ──────────────────────────────────────────────────
    # score_delta / (|spot_chg_pct| + 0.001)
    # High positive: score improved even as price moved against the structure.
    # High negative: score collapsed on a small price move.
    Column("conviction_score",   Float),
)
# ── END DIFF PATCH ──────────────────────────────────────────────────────────

# Create any missing tables
metadata.create_all(engine)


def upsert_rows(rows):
    """Upsert option_chain rows (ENHANCED with IV columns)."""
    with engine.begin() as conn:
        for r in rows:
            data = {
                "ticker":            r["ticker"],
                "expiration_date":   r["expiration_date"],
                "sector":            r["sector"],
                "industry":          r["industry"],
                "spot_price":        r.get("spot_price"),

                "call_strike_OI":    r["call_contract_with_largest_OI"][0],
                "call_volume_OI":    r["call_contract_with_largest_OI"][1],
                "call_OI_OI":        r["call_contract_with_largest_OI"][2],
                "call_iv_OI":        r["call_contract_with_largest_OI"][3],
                "call_contractSymbol_OI": r.get("call_contractSymbol_OI"),

                "call_strike_OI_2nd": r["call_contract_with_2nd_largest_OI"][0],
                "call_volume_OI_2nd": r["call_contract_with_2nd_largest_OI"][1],
                "call_OI_OI_2nd":    r["call_contract_with_2nd_largest_OI"][2],
                "call_iv_OI_2nd":    r["call_contract_with_2nd_largest_OI"][3],
                "call_contractSymbol_OI_2nd": r.get("call_contractSymbol_OI_2nd"),

                "call_strike_OI_3rd": r["call_contract_with_3rd_largest_OI"][0],
                "call_volume_OI_3rd": r["call_contract_with_3rd_largest_OI"][1],
                "call_OI_OI_3rd":    r["call_contract_with_3rd_largest_OI"][2],
                "call_iv_OI_3rd":    r["call_contract_with_3rd_largest_OI"][3],
                "call_contractSymbol_OI_3rd": r.get("call_contractSymbol_OI_3rd"),

                "call_premium_OI":    r["call_contract_with_largest_OI"][4],
                "call_premium_OI_2nd": r["call_contract_with_2nd_largest_OI"][4],
                "call_premium_OI_3rd": r["call_contract_with_3rd_largest_OI"][4],

                "put_strike_OI":     r["put_contract_with_largest_OI"][0],
                "put_volume_OI":     r["put_contract_with_largest_OI"][1],
                "put_OI_OI":         r["put_contract_with_largest_OI"][2],
                "put_iv_OI":         r["put_contract_with_largest_OI"][3],
                "put_contractSymbol_OI": r.get("put_contractSymbol_OI"),

                "put_strike_OI_2nd": r["put_contract_with_2nd_largest_OI"][0],
                "put_volume_OI_2nd": r["put_contract_with_2nd_largest_OI"][1],
                "put_OI_OI_2nd":     r["put_contract_with_2nd_largest_OI"][2],
                "put_iv_OI_2nd":     r["put_contract_with_2nd_largest_OI"][3],
                "put_contractSymbol_OI_2nd": r.get("put_contractSymbol_OI_2nd"),

                "put_strike_OI_3rd": r["put_contract_with_3rd_largest_OI"][0],
                "put_volume_OI_3rd": r["put_contract_with_3rd_largest_OI"][1],
                "put_OI_OI_3rd":     r["put_contract_with_3rd_largest_OI"][2],
                "put_iv_OI_3rd":     r["put_contract_with_3rd_largest_OI"][3],
                "put_contractSymbol_OI_3rd": r.get("put_contractSymbol_OI_3rd"),

                "put_premium_OI":     r["put_contract_with_largest_OI"][4],
                "put_premium_OI_2nd": r["put_contract_with_2nd_largest_OI"][4],
                "put_premium_OI_3rd": r["put_contract_with_3rd_largest_OI"][4],

                "call_OI_sum":       r["call_options_OI_sum"],
                "put_OI_sum":        r["put_options_OI_sum"],

                "call_strike_vol":   r["call_with_the_largest_volume"][0],
                "call_volume_vol":   r["call_with_the_largest_volume"][1],
                "call_OI_vol":       r["call_with_the_largest_volume"][2],
                "call_iv_vol":       r["call_with_the_largest_volume"][3],

                "put_strike_vol":    r["put_with_the_largest_volume"][0],
                "put_volume_vol":    r["put_with_the_largest_volume"][1],
                "put_OI_vol":        r["put_with_the_largest_volume"][2],
                "put_iv_vol":        r["put_with_the_largest_volume"][3],

                "call_vol_sum":      r["call_options_volume_sum"],
                "put_vol_sum":       r["put_options_volume_sum"],

                "otm_call_premium_total": r.get("otm_call_premium_total", 0),
                "otm_put_premium_total":  r.get("otm_put_premium_total", 0),

                "call_unusualness":  r["call_unusualness"],
                "put_unusualness":   r["put_unusualness"],
            }

            if DB_URL.startswith("sqlite"):
                stmt = option_chain.insert().prefix_with("OR REPLACE").values(**data)
            else:
                stmt = pg_insert(option_chain).values(**data)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["ticker", "expiration_date"],
                    set_={c: getattr(stmt.excluded, c)
                          for c in data if c not in ("ticker", "expiration_date")}
                )
            conn.execute(stmt)


def upsert_unusual_report(report_rows):
    """Upsert unusual_volume_report rows."""
    with engine.begin() as conn:
        for r in report_rows:
            data = {
                "ticker":          r["ticker"],
                "expiration_date": r["expiration_date"],
                "side":            r["side"],
                "sector":          r["sector"],
                "industry":        r["industry"],
                "strike":          r["strike"],
                "volume":          r["volume"],
                "openInterest":    r["openInterest"],
                "unusualness":     r["unusualness"],
                "total_spent":     r["total_spent"],
            }
            if DB_URL.startswith("sqlite"):
                stmt = unusual_vol.insert().prefix_with("OR REPLACE").values(**data)
            else:
                stmt = pg_insert(unusual_vol).values(**data)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["ticker", "expiration_date", "side"],
                    set_={c: getattr(stmt.excluded, c)
                          for c in data if c not in ("ticker", "expiration_date", "side")}
                )
            conn.execute(stmt)


def upsert_market_structure(rows):
    """Upsert market_structure_report rows."""
    with engine.begin() as conn:
        for r in rows:
            data = {
                "ticker":           r["ticker"],
                "expiration_date":  r["expiration_date"],
                "sector":           r.get("sector"),
                "industry":         r.get("industry"),
                "structure":        r["structure"],
                "pct_diff":         r["pct_diff"],
                "avg_oi":           r["avg_oi"],
                "days_to_expiry":   r["days_to_expiry"],
                "pairedness":       r["pairedness"],
                "final_score":      r["final_score"],
            }
            if DB_URL.startswith("sqlite"):
                stmt = market_structure.insert().prefix_with("OR REPLACE").values(**data)
            else:
                stmt = pg_insert(market_structure).values(**data)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["ticker", "expiration_date"],
                    set_={c: getattr(stmt.excluded, c)
                          for c in data if c not in ("ticker", "expiration_date")}
                )
            conn.execute(stmt)


# ── DIFF PATCH: upsert_snapshot_diff ───────────────────────────────────────
def upsert_snapshot_diff(rows):
    """
    Upsert pre-computed snapshot diff rows into snapshot_diff.

    Called once per ticker during ingest — immediately after
    upsert_market_structure — so the table is fully populated by the
    time the run finishes, and the Dash page can read it with a plain
    SELECT (no heavy computation at page-load time).
    """
    with engine.begin() as conn:
        for r in rows:
            data = {k: r.get(k) for k in (
                "ticker", "expiration_date", "sector", "industry",
                "days_to_expiry", "snapshot_prev", "snapshot_curr", "computed_at",
                "spot_prev", "spot_curr", "spot_chg_pct",
                "call_oi_prev", "call_oi_curr", "call_oi_delta",
                "put_oi_prev",  "put_oi_curr",  "put_oi_delta",
                "call_vol_delta", "put_vol_delta",
                "call_prem_prev", "call_prem_curr", "call_prem_delta",
                "put_prem_prev",  "put_prem_curr",  "put_prem_delta",
                "otm_call_delta", "otm_put_delta",
                "unusual_call_prev", "unusual_call_curr", "unusual_call_delta",
                "unusual_put_prev",  "unusual_put_curr",  "unusual_put_delta",
                "score_prev", "score_curr", "score_delta",
                "structure_prev", "structure_curr", "structure_flipped",
                "conviction_score",
            )}
            if DB_URL.startswith("sqlite"):
                stmt = snapshot_diff.insert().prefix_with("OR REPLACE").values(**data)
            else:
                stmt = pg_insert(snapshot_diff).values(**data)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["ticker", "expiration_date"],
                    set_={c: getattr(stmt.excluded, c)
                          for c in data if c not in ("ticker", "expiration_date")}
                )
            conn.execute(stmt)
# ── END DIFF PATCH ──────────────────────────────────────────────────────────