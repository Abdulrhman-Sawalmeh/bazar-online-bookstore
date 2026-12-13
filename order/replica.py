"""Fixed-primary order coordinator. All purchase mutations are serialized."""

from threading import RLock
from uuid import uuid4

import requests

from .catalog_client import CatalogError
from .purchase import PurchaseError
from .replica_store import (
    ReplicaError, acknowledge, apply_snapshot, begin, finish,
    initialize_replication, lookup, snapshot, valid_key,
)


class OrderReplica:
    def __init__(self, path, settings, catalog):
        self.path, self.settings, self.catalog = path, settings, catalog
        self.lock = RLock()
        initialize_replication(path)

    def _remote(self, method, path, payload=None, headers=None):
        try:
            response = requests.request(
                method, self.settings.peer_url.rstrip("/") + path,
                json=payload, headers=headers, timeout=self.settings.timeout,
                allow_redirects=False,
            )
            body = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise ReplicaError("order_replica_unavailable") from exc
        if response.status_code != 200:
            reason = body.get("reason", "order_replica_unavailable") if isinstance(body, dict) else "order_replica_unavailable"
            raise ReplicaError(reason, response.status_code)
        if not isinstance(body, dict):
            raise ReplicaError("invalid_order_replica_response")
        return body

    def _sync(self, force=False):
        state = snapshot(self.path)
        if force or state["acknowledged"] != state["version"]:
            try:
                reply = self._remote("POST", "/replica/snapshot", state)
                if (reply.get("version"), reply.get("digest")) != (state["version"], state["digest"]):
                    raise ReplicaError("order_ack_mismatch")
            except ReplicaError as exc:
                raise ReplicaError("order_replication_pending") from exc
            acknowledge(self.path, state["version"])
        return state

    def state(self, force=False):
        if self.settings.role != "primary":
            raise ReplicaError("primary_required", 403)
        with self.lock:
            state = self._sync(force)
            return {"version": state["version"], "digest": state["digest"]}

    def receive(self, state):
        if self.settings.role != "secondary":
            raise ReplicaError("secondary_required", 403)
        return apply_snapshot(self.path, state)

    def orders(self):
        if self.settings.role == "primary":
            with self.lock:
                state = self._sync()
        else:
            state = snapshot(self.path)
            primary = self._remote("GET", "/replica/state")
            if (state["version"], state["digest"]) != (primary.get("version"), primary.get("digest")):
                raise ReplicaError("order_replica_not_current")
        return sorted(
            [{k: v for k, v in row.items() if k != "rejection_reason"}
             for row in state["orders"] if row["status"] == "completed"],
            key=lambda row: (row["created_at"], row["order_id"]),
        )

    def purchase(self, item_id, key=None):
        key = str(uuid4()) if key is None else key
        if not valid_key(key):
            raise PurchaseError("invalid_idempotency_key", 400)
        if self.settings.role == "secondary":
            try:
                return self._remote("POST", f"/purchase/{item_id}", headers={"Idempotency-Key": key})
            except ReplicaError as exc:
                raise PurchaseError(exc.reason, exc.status, key) from exc
        with self.lock:
            try:
                return self._purchase(item_id, key)
            except ReplicaError as exc:
                raise PurchaseError(exc.reason, exc.status, key) from exc

    def _purchase(self, item_id, key):
        self._sync()
        row = lookup(self.path, key)
        if row and row["item_id"] != item_id:
            raise PurchaseError("idempotency_key_conflict", 409, key)
        if row is None:
            try:
                book = self.catalog.info(item_id)
            except CatalogError as exc:
                raise PurchaseError(exc.reason, exc.status, key) from exc
            # Persist and replicate intent before any inventory mutation.
            begin(self.path, key, item_id, book)
            self._sync()
            row = lookup(self.path, key)
        if row["status"] == "rejected":
            raise PurchaseError(row["rejection_reason"] or "out_of_stock", 409, key)
        if row["status"] != "completed":
            try:
                # This ID is stable across retries, even if a reply was lost.
                updated = self.catalog.decrement(item_id, mutation_id="order:" + key)
            except CatalogError as exc:
                if exc.uncertain or exc.status >= 500:
                    raise PurchaseError("purchase_outcome_uncertain", 503, key) from exc
                finish(self.path, key, "rejected", reason=exc.reason)
                self._sync()
                raise PurchaseError(exc.reason, exc.status, key) from exc
            finish(self.path, key, "completed", price=updated["price"])
            self._sync()
            row = lookup(self.path, key)
        return {
            "status": "success", "order_id": key, "item_id": item_id,
            "message": f"bought book {row['book_title']}", "price": row["price"],
        }
