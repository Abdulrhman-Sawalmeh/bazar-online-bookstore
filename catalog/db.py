"""SQLite connection and schema management for the catalog service."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .books import BOOKS, LAB2_BOOKS


@contextmanager
def connect(db_path):
    """Give every request its own connection and release it reliably."""
    connection = sqlite3.connect(db_path, timeout=10, isolation_level=None)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
    finally:
        connection.close()


def initialize(db_path, include_lab2=False):
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with connect(db_path) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("BEGIN IMMEDIATE")
        try:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS books (
                    id INTEGER PRIMARY KEY,
                    title TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    quantity INTEGER NOT NULL CHECK(quantity >= 0),
                    price INTEGER NOT NULL CHECK(price >= 0)
                )
            """)
            # Never overwrite stock or prices that were changed in a previous run.
            connection.executemany(
                "INSERT OR IGNORE INTO books VALUES (?, ?, ?, ?, ?)",
                BOOKS + LAB2_BOOKS if include_lab2 else BOOKS,
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
