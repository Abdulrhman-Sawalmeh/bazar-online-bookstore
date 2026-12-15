"""Durable catalog replication state. All writes use local SQLite transactions."""

from contextlib import contextmanager
import hashlib
import json

from .db import connect
from .inventory import InventoryError, MAX_INTEGER, validate_update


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
        conn.execute("""CREATE TABLE IF NOT EXISTS replica_meta (
            singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
            version INTEGER NOT NULL,
            acknowledged INTEGER NOT NULL
        )""")
        conn.execute("INSERT OR IGNORE INTO replica_meta VALUES (1, 0, -1)")
        conn.execute("""CREATE TABLE IF NOT EXISTS catalog_mutations (
            mutation_id TEXT PRIMARY KEY,
            item_id INTEGER NOT NULL,
            payload TEXT NOT NULL,
            result TEXT NOT NULL
        )""")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(rows):
    return hashlib.sha256(canonical(rows).encode("utf-8")).hexdigest()


def _snapshot(conn):
    version, acknowledged = conn.execute(
        "SELECT version, acknowledged FROM replica_meta WHERE singleton=1"
    ).fetchone()
    rows = [dict(row) for row in conn.execute("SELECT * FROM books ORDER BY id")]
    return {"version": version, "acknowledged": acknowledged, "books": rows, "digest": digest(rows)}


def snapshot(path):
    with connect(path) as conn:
        conn.execute("BEGIN")
        return _snapshot(conn)


def mutate(path, item_id, payload, mutation_id=None):
    payload = validate_update(payload)
    if mutation_id is not None and (not isinstance(mutation_id, str) or not 1 <= len(mutation_id) <= 128):
        raise InventoryError("invalid_mutation_id", 400)
    rejected = None
    with transaction(path) as conn:
        if mutation_id is not None:
            prior = conn.execute("SELECT * FROM catalog_mutations WHERE mutation_id=?", (mutation_id,)).fetchone()
            if prior:
                if prior["item_id"] != item_id or prior["payload"] != canonical(payload):
                    raise InventoryError("mutation_id_conflict", 409)
                result = json.loads(prior["result"])
                if "_rejection" in result:
                    raise InventoryError(result["_rejection"], result["status"])
                return result
        row = conn.execute("SELECT * FROM books WHERE id=?", (item_id,)).fetchone()
        if row is None:
            rejected = InventoryError("not_found", 404)
        else:
            quantity = row["quantity"] + payload.get("quantity_delta", 0)
            if quantity < 0:
                rejected = InventoryError("out_of_stock", 409)
            elif quantity > MAX_INTEGER:
                rejected = InventoryError("quantity_overflow", 400)
        if rejected is not None:
            if mutation_id is None:
                raise rejected
            # Persist definitive rejections as well as successes. A lost rejection
            # reply must not become a successful purchase after a later restock.
            result = {"_rejection": rejected.reason, "status": rejected.status}
        else:
            price = payload.get("price", row["price"])
            conn.execute("UPDATE books SET quantity=?, price=? WHERE id=?", (quantity, price, item_id))
            conn.execute("UPDATE replica_meta SET version=version+1 WHERE singleton=1")
            result = dict(row)
            result.update(quantity=quantity, price=price)
        if mutation_id is not None:
            conn.execute("INSERT INTO catalog_mutations VALUES (?, ?, ?, ?)",
                         (mutation_id, item_id, canonical(payload), canonical(result)))
    # Raise only after the rejection record has been committed.
    if rejected is not None:
        raise rejected
    return result


def acknowledge(path, version):
    with transaction(path) as conn:
        updated = conn.execute(
            "UPDATE replica_meta SET acknowledged=? WHERE singleton=1 AND version=?", (version, version)
        )
        if updated.rowcount != 1:
            raise InventoryError("replica_version_changed", 503)


def apply_snapshot(path, state):
    if not isinstance(state, dict):
        raise InventoryError("invalid_snapshot", 400)
    version, rows = state.get("version"), state.get("books")
    if type(version) is not int or not 0 <= version <= MAX_INTEGER or not isinstance(rows, list):
        raise InventoryError("invalid_snapshot", 400)
    ids = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"id", "title", "topic", "quantity", "price"}:
            raise InventoryError("invalid_snapshot", 400)
        if (type(row["id"]) is not int or not 1 <= row["id"] <= MAX_INTEGER
                or any(type(row[key]) is not int or not 0 <= row[key] <= MAX_INTEGER for key in ("quantity", "price"))
                or any(not isinstance(row[key], str) or not row[key] for key in ("title", "topic"))):
            raise InventoryError("invalid_snapshot", 400)
        ids.append(row["id"])
    if not ids or ids != sorted(set(ids)) or state.get("digest") != digest(rows):
        raise InventoryError("invalid_snapshot", 400)
    with transaction(path) as conn:
        current = _snapshot(conn)
        if version < current["version"]:
            raise InventoryError("stale_snapshot", 409)
        if version == current["version"] and current["digest"] != state["digest"] and current["acknowledged"] >= 0:
            raise InventoryError("snapshot_conflict", 409)
        # Full snapshots replace absolute values, so retries never reapply a delta.
        conn.execute("DELETE FROM books")
        conn.executemany("INSERT INTO books VALUES (?, ?, ?, ?, ?)",
                         [(b["id"], b["title"], b["topic"], b["quantity"], b["price"]) for b in rows])
        conn.execute("UPDATE replica_meta SET version=?, acknowledged=? WHERE singleton=1", (version, version))
    return {"version": version, "digest": state["digest"]}
