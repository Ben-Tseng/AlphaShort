from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import numpy as np

from .config import DB_PATH, DEFAULT_WATCHLIST


def get_conn(db_path: Path | None = None) -> sqlite3.Connection:
    path = Path(db_path or DB_PATH)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn: sqlite3.Connection, schema_path: Path) -> None:
    conn.executescript(schema_path.read_text(encoding="utf-8"))
    conn.commit()


def normalize_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (np.floating, float)) and np.isnan(value):
        return None
    if isinstance(value, (np.integer,)):
        return int(value)
    return value


def upsert_row(conn: sqlite3.Connection, table: str, data: dict[str, Any], conflict_cols: list[str]) -> None:
    columns = list(data.keys())
    placeholders = ", ".join(["?" for _ in columns])
    updates = ", ".join([f"{col}=excluded.{col}" for col in columns if col not in conflict_cols])
    sql = (
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders}) "
        f"ON CONFLICT({', '.join(conflict_cols)}) DO UPDATE SET {updates}"
    )
    values = [normalize_value(data[col]) for col in columns]
    conn.execute(sql, values)


def get_watchlist(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT ticker, tag, created_at FROM watchlist ORDER BY ticker").fetchall()


def ensure_watchlist(conn: sqlite3.Connection) -> None:
    row = conn.execute("SELECT COUNT(1) AS n FROM watchlist").fetchone()
    if row and row["n"] == 0:
        for ticker in DEFAULT_WATCHLIST:
            conn.execute(
                "INSERT INTO watchlist(ticker, tag) VALUES(?, ?) ON CONFLICT(ticker) DO NOTHING",
                (ticker, "seed"),
            )
        conn.commit()


def add_watchlist_ticker(conn: sqlite3.Connection, ticker: str, tag: str = "manual") -> None:
    clean = ticker.strip().upper()
    if not clean:
        return
    conn.execute(
        "INSERT INTO watchlist(ticker, tag) VALUES(?, ?) ON CONFLICT(ticker) DO UPDATE SET tag=excluded.tag",
        (clean, tag),
    )
    conn.commit()


def remove_watchlist_ticker(conn: sqlite3.Connection, ticker: str) -> None:
    conn.execute("DELETE FROM watchlist WHERE ticker=?", (ticker.strip().upper(),))
    conn.commit()
