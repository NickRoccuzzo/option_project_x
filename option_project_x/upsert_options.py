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

    # WHOLE-CHAIN premium totals for this expiration.
    # flow = SUM(volume x lastPrice x 100)  -> dollars traded
    # oi   = SUM(openInterest x lastPrice x 100) -> notional open
    Column("call_chain_flow_premium", Integer),
    Column("put_chain_flow_premium",  Integer),
    Column("call_chain_oi_premium",   Integer),
    Column("put_chain_oi_premium",    Integer),
    Column("call_chain_contracts",    Integer),
    Column("put_chain_contracts",     Integer),

    # Quote + last-trade context for the two top-volume contracts
    Column("call_lastPrice_vol",  Float),
    Column("call_bid_vol",        Float),
    Column("call_ask_vol",        Float),
    Column("call_lastTrade_vol",  String),
    Column("put_lastPrice_vol",   Float),
    Column("put_bid_vol",         Float),
    Column("put_ask_vol",         Float),
    Column("put_lastTrade_vol",   String),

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
    Column("last_price",     Float),
    Column("bid",            Float),
    Column("ask",            Float),
    Column("last_trade_date",String),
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

# ─── snapshot_diff (OI change tracking) ────────────────────────────────────
# One row per (ticker, expiration_date) per ingest run.
# Written during ingest — zero computation at page load.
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

    # Spot price
    Column("spot_prev",        Float),
    Column("spot_curr",        Float),
    Column("spot_chg_pct",     Float),    # (curr/prev - 1) * 100

    # Chain-wide open interest totals
    Column("call_oi_prev",     Integer),
    Column("call_oi_curr",     Integer),
    Column("call_oi_delta",    Integer),  # positive = OI built up
    Column("put_oi_prev",      Integer),
    Column("put_oi_curr",      Integer),
    Column("put_oi_delta",     Integer),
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

                "call_chain_flow_premium": r.get("call_chain_flow_premium", 0),
                "put_chain_flow_premium":  r.get("put_chain_flow_premium", 0),
                "call_chain_oi_premium":   r.get("call_chain_oi_premium", 0),
                "put_chain_oi_premium":    r.get("put_chain_oi_premium", 0),
                "call_chain_contracts":    r.get("call_chain_contracts", 0),
                "put_chain_contracts":     r.get("put_chain_contracts", 0),

                "call_lastPrice_vol": r.get("call_last_price"),
                "call_bid_vol":       r.get("call_bid_vol"),
                "call_ask_vol":       r.get("call_ask_vol"),
                "call_lastTrade_vol": r.get("call_lastTrade_vol"),
                "put_lastPrice_vol":  r.get("put_last_price"),
                "put_bid_vol":        r.get("put_bid_vol"),
                "put_ask_vol":        r.get("put_ask_vol"),
                "put_lastTrade_vol":  r.get("put_lastTrade_vol"),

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
                "last_price":      r.get("last_price"),
                "bid":             r.get("bid"),
                "ask":             r.get("ask"),
                "last_trade_date": r.get("last_trade_date"),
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


def upsert_snapshot_diff(rows):
    """Upsert snapshot_diff rows (OI change tracking only)."""
    with engine.begin() as conn:
        for r in rows:
            data = {k: r.get(k) for k in (
                "ticker"
                "", "expiration_date", "sector", "industry",
                "days_to_expiry", "snapshot_prev", "snapshot_curr", "computed_at",
                "spot_prev", "spot_curr", "spot_chg_pct",
                "call_oi_prev", "call_oi_curr", "call_oi_delta",
                "put_oi_prev",  "put_oi_curr",  "put_oi_delta",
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