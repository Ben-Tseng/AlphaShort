from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
DB_PATH = Path(os.getenv("ALPHALENS_DB_PATH", BASE_DIR / "alphalens.db"))
SCHEMA_PATH = BASE_DIR / "schema.sql"
DEFAULT_WATCHLIST = ["DOCU", "ZM", "TWLO"]
DATA_SOURCE = "yfinance"
