# File: option_project_x/upsert_options.py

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
    # OI-based (largest by Open Interest)
    Column("call_strike_OI", Float),
    Column("call_volume_OI", Integer),
    Column("call_OI_OI",     Integer),
    Column("call_iv_OI",     Float),  # NEW: IV for largest OI call
    Column("call_strike_OI_2nd", Float),
    Column("call_volume_OI_2nd", Integer),
    Column("call_OI_OI_2nd", Integer),
    Column("call_iv_OI_2nd", Float),  # NEW
    Column("call_strike_OI_3rd", Float),
    Column("call_volume_OI_3rd", Integer),
    Column("call_OI_OI_3rd", Integer),
    Column("call_iv_OI_3rd", Float),  # NEW
    Column("put_strike_OI",  Float),
    Column("put_volume_OI",  Integer),
    Column("put_OI_OI",      Integer),
    Column("put_iv_OI",      Float),  # NEW: IV for largest OI put
    Column("put_strike_OI_2nd", Float),
    Column("put_volume_OI_2nd", Integer),
    Column("put_OI_OI_2nd", Integer),
    Column("put_iv_OI_2nd", Float),  # NEW
    Column("put_strike_OI_3rd", Float),
    Column("put_volume_OI_3rd", Integer),
    Column("put_OI_OI_3rd", Integer),
    Column("put_iv_OI_3rd", Float),  # NEW
    # PREMIUM section
    Column("call_premium_OI",     Integer),  # Premium for largest OI call
    Column("call_premium_OI_2nd", Integer),  # Premium for 2nd largest OI call
    Column("call_premium_OI_3rd", Integer),  # Premium for 3rd largest OI call
    Column("put_premium_OI",     Integer),  # Premium for largest OI put
    Column("put_premium_OI_2nd", Integer),  # Premium for 2nd largest OI put
    Column("put_premium_OI_3rd", Integer),  # Premium for 3rd largest OI put
    # OI sums
    Column("call_OI_sum",    Integer),
    Column("put_OI_sum",     Integer),
    # Volume-based (largest by Volume)
    Column("call_strike_vol",Float),
    Column("call_volume_vol",Integer),
    Column("call_OI_vol",    Integer),
    Column("call_iv_vol",    Float),  # NEW: IV for largest volume call
    Column("put_strike_vol", Float),
    Column("put_volume_vol", Integer),
    Column("put_OI_vol",     Integer),
    Column("put_iv_vol",     Float),  # NEW: IV for largest volume put
    # Volume sums
    Column("call_vol_sum",   Float),
    Column("put_vol_sum",    Float),
    # Unusual volume flags
    Column("call_unusualness",String),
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

# ─── gex_report (NEW) ──────────────────────────────────────────────────────
gex_report = Table(
    "gex_report", metadata,
    Column("ticker",           String,  primary_key=True, nullable=False),
    Column("expiration_date",  String,  primary_key=True, nullable=False),
    Column("sector",           String),
    Column("industry",         String),
    Column("spot_price",       Float),
    Column("total_call_gex",   Float),
    Column("total_put_gex",    Float),
    Column("net_gex",          Float),
    Column("gex_regime",       String),   # NEGATIVE_GAMMA, POSITIVE_GAMMA, NEUTRAL
    Column("gex_strength",     Float),    # 0-5+ intensity score
    Column("gamma_weighted_strike_call", Float),
    Column("gamma_weighted_strike_put",  Float),
    Column("call_gamma_sum",   Float),
    Column("put_gamma_sum",    Float),
    Column("days_to_expiry",   Integer),
)

# ─── gex_ranked_plays (NEW) ────────────────────────────────────────────────
# This combines market_structure + GEX analysis for the ranked view
gex_ranked_plays = Table(
    "gex_ranked_plays", metadata,
    Column("ticker",           String,  primary_key=True, nullable=False),
    Column("expiration_date",  String,  primary_key=True, nullable=False),
    Column("sector",           String),
    Column("industry",         String),
    Column("structure",        String),  # BULLISH/BEARISH from market_structure
    Column("gex_regime",       String),  # NEGATIVE_GAMMA/POSITIVE_GAMMA/NEUTRAL
    Column("interpretation",   String),  # ACCELERATOR_BULLISH, PIN_RISK, etc.
    Column("base_score",       Float),   # Original market_structure score
    Column("gex_multiplier",   Float),   # GEX impact multiplier
    Column("gex_adjusted_score", Float), # Final score
    Column("net_gex",          Float),
    Column("avg_oi",           Float),
    Column("days_to_expiry",   Integer),
    Column("pct_diff",         Float),
    Column("spot_price",       Float),
)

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
                "call_strike_OI":    r["call_contract_with_largest_OI"][0],
                "call_volume_OI":    r["call_contract_with_largest_OI"][1],
                "call_OI_OI":        r["call_contract_with_largest_OI"][2],
                "call_iv_OI":        r["call_contract_with_largest_OI"][3],  # NEW
                "call_strike_OI_2nd": r["call_contract_with_2nd_largest_OI"][0],
                "call_volume_OI_2nd": r["call_contract_with_2nd_largest_OI"][1],
                "call_OI_OI_2nd":    r["call_contract_with_2nd_largest_OI"][2],
                "call_iv_OI_2nd":    r["call_contract_with_2nd_largest_OI"][3],  # NEW
                "call_strike_OI_3rd": r["call_contract_with_3rd_largest_OI"][0],
                "call_volume_OI_3rd": r["call_contract_with_3rd_largest_OI"][1],
                "call_OI_OI_3rd":    r["call_contract_with_3rd_largest_OI"][2],
                "call_iv_OI_3rd":    r["call_contract_with_3rd_largest_OI"][3],  # NEW
                "call_premium_OI": r["call_contract_with_largest_OI"][4],  # Premium
                "call_premium_OI_2nd": r["call_contract_with_2nd_largest_OI"][4],
                "call_premium_OI_3rd": r["call_contract_with_3rd_largest_OI"][4],
                "put_strike_OI":     r["put_contract_with_largest_OI"][0],
                "put_volume_OI":     r["put_contract_with_largest_OI"][1],
                "put_OI_OI":         r["put_contract_with_largest_OI"][2],
                "put_iv_OI":         r["put_contract_with_largest_OI"][3],  # NEW
                "put_strike_OI_2nd": r["put_contract_with_2nd_largest_OI"][0],
                "put_volume_OI_2nd": r["put_contract_with_2nd_largest_OI"][1],
                "put_OI_OI_2nd":     r["put_contract_with_2nd_largest_OI"][2],
                "put_iv_OI_2nd":     r["put_contract_with_2nd_largest_OI"][3],  # NEW
                "put_strike_OI_3rd": r["put_contract_with_3rd_largest_OI"][0],
                "put_volume_OI_3rd": r["put_contract_with_3rd_largest_OI"][1],
                "put_OI_OI_3rd":     r["put_contract_with_3rd_largest_OI"][2],
                "put_iv_OI_3rd":     r["put_contract_with_3rd_largest_OI"][3],  # NEW
                "put_premium_OI": r["put_contract_with_largest_OI"][4],  # Premium
                "put_premium_OI_2nd": r["put_contract_with_2nd_largest_OI"][4],
                "put_premium_OI_3rd": r["put_contract_with_3rd_largest_OI"][4],
                "call_OI_sum":       r["call_options_OI_sum"],
                "put_OI_sum":        r["put_options_OI_sum"],
                "call_strike_vol":   r["call_with_the_largest_volume"][0],
                "call_volume_vol":   r["call_with_the_largest_volume"][1],
                "call_OI_vol":       r["call_with_the_largest_volume"][2],
                "call_iv_vol":       r["call_with_the_largest_volume"][3],  # NEW
                "put_strike_vol":    r["put_with_the_largest_volume"][0],
                "put_volume_vol":    r["put_with_the_largest_volume"][1],
                "put_OI_vol":        r["put_with_the_largest_volume"][2],
                "put_iv_vol":        r["put_with_the_largest_volume"][3],  # NEW
                "call_vol_sum":      r["call_options_volume_sum"],
                "put_vol_sum":       r["put_options_volume_sum"],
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


def upsert_gex_report(rows):
    """Upsert gex_report rows (NEW)."""
    with engine.begin() as conn:
        for r in rows:
            data = {
                "ticker":           r["ticker"],
                "expiration_date":  r["expiration_date"],
                "sector":           r.get("sector"),
                "industry":         r.get("industry"),
                "spot_price":       r["spot_price"],
                "total_call_gex":   r["total_call_gex"],
                "total_put_gex":    r["total_put_gex"],
                "net_gex":          r["net_gex"],
                "gex_regime":       r["gex_regime"],
                "gex_strength":     r["gex_strength"],
                "gamma_weighted_strike_call": r["gamma_weighted_strike_call"],
                "gamma_weighted_strike_put":  r["gamma_weighted_strike_put"],
                "call_gamma_sum":   r["call_gamma_sum"],
                "put_gamma_sum":    r["put_gamma_sum"],
                "days_to_expiry":   r["days_to_expiry"],
            }
            if DB_URL.startswith("sqlite"):
                stmt = gex_report.insert().prefix_with("OR REPLACE").values(**data)
            else:
                stmt = pg_insert(gex_report).values(**data)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["ticker", "expiration_date"],
                    set_={c: getattr(stmt.excluded, c)
                          for c in data if c not in ("ticker", "expiration_date")}
                )
            conn.execute(stmt)


def upsert_gex_ranked_plays(rows):
    """Upsert gex_ranked_plays rows (NEW)."""
    with engine.begin() as conn:
        for r in rows:
            data = {
                "ticker":           r["ticker"],
                "expiration_date":  r["expiration_date"],
                "sector":           r.get("sector"),
                "industry":         r.get("industry"),
                "structure":        r["structure"],
                "gex_regime":       r["gex_regime"],
                "interpretation":   r["interpretation"],
                "base_score":       r["base_score"],
                "gex_multiplier":   r["gex_multiplier"],
                "gex_adjusted_score": r["gex_adjusted_score"],
                "net_gex":          r["net_gex"],
                "avg_oi":           r.get("avg_oi", 0),
                "days_to_expiry":   r["days_to_expiry"],
                "pct_diff":         r.get("pct_diff", 0),
                "spot_price":       r["spot_price"],
            }
            if DB_URL.startswith("sqlite"):
                stmt = gex_ranked_plays.insert().prefix_with("OR REPLACE").values(**data)
            else:
                stmt = pg_insert(gex_ranked_plays).values(**data)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["ticker", "expiration_date"],
                    set_={c: getattr(stmt.excluded, c)
                          for c in data if c not in ("ticker", "expiration_date")}
                )
            conn.execute(stmt)
