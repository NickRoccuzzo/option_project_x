# File: option_project_x/scripts/db_utils.py
"""
Shared database path resolution.

All Dash pages import get_latest_db() from here instead of
hardcoding 'options.db' — this ensures every page always reads
from the most recent timestamped snapshot file.
"""

import re
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

_DB_GLOB = "options_*.db"
_TS_RE   = re.compile(r"options_(\d{8}_\d{6})\.db")
_DB_DIR  = Path(".")


def get_latest_db() -> Path:
    """
    Return the Path of the most recent options_YYYYMMDD_HHMMSS.db file
    found in the working directory.

    Falls back to the legacy 'options.db' if no timestamped file exists,
    so the app keeps working during development / first-run before any
    scheduled query has run.

    Raises FileNotFoundError if neither is found.
    """
    candidates = sorted(
        [p for p in _DB_DIR.glob(_DB_GLOB) if _TS_RE.match(p.name)],
        key=lambda p: _TS_RE.match(p.name).group(1),
    )
    if candidates:
        latest = candidates[-1]
        logger.debug(f"DB resolved to: {latest.name}")
        return latest

    # Legacy fallback
    fallback = _DB_DIR / "options.db"
    if fallback.exists():
        logger.warning("No timestamped DB found — falling back to options.db")
        return fallback

    raise FileNotFoundError(
        "No options_*.db or options.db found in the working directory. "
        "Run query_options.py first."
    )