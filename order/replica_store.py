"""Transactional order state for the fixed-primary replication protocol."""

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import re

from .db import connect

FIELDS = ("order_id", "item_id", "book_title", "price", "created_at", "status", "rejection_reason")
MAX_INT = 2**63 - 1


class ReplicaError(Exception):
    def __init__(self, reason, status=503):
        super().__init__(reason)
        self.reason, self.status = reason, status


def valid_key(key):
    return isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,100}", key) is not None


@contextmanager
def transaction(path):
    with connect(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def initialize_replication(path):
    with transaction(path) as conn:
        if "rejection_reason" not in {row["name"] for row in conn.execute("PRAGMA table_info(orders)")}:
            conn.execute("ALTER TABLE orders ADD COLUMN rejection_reason TEXT")
        conn.execute("""CREATE TABLE IF NOT EXISTS order_replica_meta (
            singleton INTEGER PRIMARY KEY CHECK(singleton=1),
            version INTEGER NOT NULL,
            acknowledged INTEGER NOT NULL
        )""")
        conn.execute("INSERT OR IGNORE INTO order_replica_meta VALUES (1,0,-1)")


def digest(rows):
    return hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def _snapshot(conn):
    version, ack = conn.execute("SELECT version, acknowledged FROM order_replica_meta WHERE singleton=1").fetchone()
    rows = [dict(row) for row in conn.execute("SELECT * FROM orders ORDER BY order_id")]
    return {"version": version, "acknowledged": ack, "orders": rows, "digest": digest(rows)}


def snapshot(path):
    with connect(path) as conn:
        conn.execute("BEGIN")
        return _snapshot(conn)


def lookup(path, key):
    with connect(path) as conn:
        row = conn.execute("SELECT * FROM orders WHERE order_id=?", (key,)).fetchone()
        return dict(row) if row else None


def _bump(conn):
    conn.execute("UPDATE order_replica_meta SET version=version+1 WHERE singleton=1")


def begin(path, key, item_id, book):
    with transaction(path) as conn:
        conn.execute("""INSERT INTO orders
            (order_id,item_id,book_title,price,created_at,status)
            VALUES (?,?,?,?,?,'pending')""",
            (key, item_id, book["title"], book["price"], datetime.now(timezone.utc).isoformat()))
        _bump(conn)


def finish(path, key, status, price=None, reason=None):
    if status not in {"completed", "rejected"}:
        raise ValueError("Invalid terminal order status")
    with transaction(path) as conn:
        result = conn.execute("""UPDATE orders SET status=?,price=COALESCE(?,price),rejection_reason=?
            WHERE order_id=? AND status IN ('pending','uncertain')""",
            (status, price, reason, key))
        if result.rowcount != 1:
            raise ReplicaError("order_state_conflict")
        _bump(conn)


def acknowledge(path, version):
    with transaction(path) as conn:
        if conn.execute("UPDATE order_replica_meta SET acknowledged=? WHERE singleton=1 AND version=?",
                        (version, version)).rowcount != 1:
            raise ReplicaError("order_version_changed")


def apply_snapshot(path, state):
    if not isinstance(state, dict):
        raise ReplicaError("invalid_order_snapshot", 400)
    version, rows = state.get("version"), state.get("orders")
    if type(version) is not int or not 0 <= version <= MAX_INT or not isinstance(rows, list):
        raise ReplicaError("invalid_order_snapshot", 400)
    ids = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != set(FIELDS):
            raise ReplicaError("invalid_order_snapshot", 400)
        if (not valid_key(row["order_id"]) or type(row["item_id"]) is not int
                or not 1 <= row["item_id"] <= MAX_INT or type(row["price"]) is not int
                or not 0 <= row["price"] <= MAX_INT
                or any(not isinstance(row[k], str) or not row[k] for k in ("book_title","created_at"))
                or not isinstance(row["status"], str)
                or row["status"] not in {"pending","uncertain","completed","rejected"}
                or (row["rejection_reason"] is not None and not isinstance(row["rejection_reason"], str))):
            raise ReplicaError("invalid_order_snapshot", 400)
        ids.append(row["order_id"])
    if ids != sorted(set(ids)) or state.get("digest") != digest(rows):
        raise ReplicaError("invalid_order_snapshot", 400)
    with transaction(path) as conn:
        current = _snapshot(conn)
        if version < current["version"]:
            raise ReplicaError("stale_order_snapshot", 409)
        if version == current["version"] and current["digest"] != state["digest"] and current["acknowledged"] >= 0:
            raise ReplicaError("order_snapshot_conflict", 409)
        conn.execute("DELETE FROM orders")
        conn.executemany("INSERT INTO orders (order_id,item_id,book_title,price,created_at,status,rejection_reason) VALUES (?,?,?,?,?,?,?)",
                         [tuple(row[k] for k in FIELDS) for row in rows])
        conn.execute("UPDATE order_replica_meta SET version=?,acknowledged=? WHERE singleton=1", (version,version))
    return {"version":version,"digest":state["digest"]}
