"""SQLite persistence owned exclusively by the order service."""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


@contextmanager
def connect(path):
    connection = sqlite3.connect(path, timeout=10, isolation_level=None)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
    finally:
        connection.close()


def initialize(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                order_id TEXT PRIMARY KEY,
                item_id INTEGER NOT NULL,
                book_title TEXT NOT NULL,
                price INTEGER NOT NULL CHECK(price >= 0),
                created_at TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('pending', 'completed', 'rejected', 'uncertain'))
            )
        """)


def begin_order(path, item_id, title, price):
    order_id = str(uuid4())
    with connect(path) as connection:
        connection.execute(
            "INSERT INTO orders VALUES (?, ?, ?, ?, ?, 'pending')",
            (order_id, item_id, title, price, datetime.now(timezone.utc).isoformat()),
        )
    return order_id


def finish_order(path, order_id, status, price=None):
    with connect(path) as connection:
        result = connection.execute(
            "UPDATE orders SET status = ?, price = COALESCE(?, price) WHERE order_id = ? AND status = 'pending'",
            (status, price, order_id),
        )
        if result.rowcount != 1:
            raise sqlite3.DatabaseError("Pending order not found")


def list_orders(path):
    """Expose completed orders only; retain incomplete attempts for investigation."""
    with connect(path) as connection:
        rows = connection.execute(
            "SELECT * FROM orders WHERE status = 'completed' ORDER BY created_at, order_id"
        ).fetchall()
        return [dict(row) for row in rows]
