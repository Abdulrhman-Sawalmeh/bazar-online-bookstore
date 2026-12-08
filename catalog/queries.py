"""Read-only catalog operations."""

from .db import connect


def search_books(db_path, topic):
    with connect(db_path) as connection:
        rows = connection.execute(
            "SELECT id, title FROM books WHERE lower(topic) = lower(?) ORDER BY id",
            (topic.strip(),),
        ).fetchall()
        return [dict(row) for row in rows]


def get_book(db_path, item_id):
    with connect(db_path) as connection:
        row = connection.execute(
            "SELECT title, quantity, price FROM books WHERE id = ?", (item_id,)
        ).fetchone()
        return dict(row) if row is not None else None
