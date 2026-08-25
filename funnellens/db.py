"""Database setup and query execution. Standard library sqlite3 only."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .generate import Config, generate

QUERY_DIR = Path(__file__).parent / "queries"
SCHEMA = Path(__file__).parent / "schema.sql"

__all__ = ["build", "run_query", "fetch", "QUERY_DIR"]


def build(path: str = ":memory:", config: Config | None = None) -> tuple[sqlite3.Connection, dict]:
    """Create the schema and populate it. Returns (connection, row counts)."""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA.read_text())
    counts = generate(conn, config)
    return conn, counts


def run_query(conn: sqlite3.Connection, name: str) -> list[sqlite3.Row]:
    """Execute a named .sql file from the queries directory."""
    sql_path = QUERY_DIR / f"{name}.sql"
    if not sql_path.exists():
        available = ", ".join(sorted(p.stem for p in QUERY_DIR.glob("*.sql")))
        raise FileNotFoundError(f"no query named {name!r}. available: {available}")
    return conn.execute(sql_path.read_text()).fetchall()


def fetch(conn: sqlite3.Connection, sql: str) -> list[sqlite3.Row]:
    return conn.execute(sql).fetchall()
