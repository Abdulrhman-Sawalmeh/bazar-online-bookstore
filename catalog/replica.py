"""Fixed-primary catalog coordinator with synchronous snapshot replication.

One threaded process per replica. Reads fail closed while state is uncertain.
"""

from threading import RLock

import requests

from .inventory import InventoryError, validate_update
from .cache_fence import CacheFence
from .replica_store import acknowledge, apply_snapshot, initialize_replication, mutate, snapshot


class CatalogReplica:
    def __init__(self, path, settings):
        self.path = path
        self.settings = settings
        self.lock = RLock()
        initialize_replication(path)
        self.fence = (CacheFence(path, settings.frontend_url, settings.timeout)
                      if settings.frontend_url else None)

    def _remote(self, method, path, payload=None, headers=None):
        try:
            response = requests.request(
                method, self.settings.peer_url.rstrip("/") + path,
                json=payload, headers=headers, timeout=self.settings.timeout,
                allow_redirects=False,
            )
            body = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise InventoryError("replica_unavailable", 503) from exc
        if response.status_code != 200:
            if response.status_code in {400, 404, 409} and isinstance(body, dict):
                raise InventoryError(body.get("reason", "replica_rejected"), response.status_code)
            raise InventoryError("replica_unavailable", 503)
        if not isinstance(body, dict):
            raise InventoryError("invalid_replica_response", 503)
        return body

    def _sync(self, force=False):
        state = snapshot(self.path)
        if force or state["acknowledged"] != state["version"]:
            try:
                reply = self._remote("POST", "/replica/snapshot", state)
                if (reply.get("version"), reply.get("digest")) != (state["version"], state["digest"]):
                    raise InventoryError("replica_ack_mismatch", 503)
            except InventoryError as exc:
                raise InventoryError("replication_pending", 503) from exc
            acknowledge(self.path, state["version"])
        return state

    def _ready(self, force=False):
        state = self._sync(force)
        if self.fence is not None:
            self.fence.release_pending()
        return state

    def state(self):
        if self.settings.role != "primary":
            raise InventoryError("primary_required", 403)
        with self.lock:
            state = self._ready()
            return {"version": state["version"], "digest": state["digest"]}

    def reconcile(self):
        if self.settings.role != "primary":
            raise InventoryError("primary_required", 403)
        with self.lock:
            state = self._ready(force=True)
            return {"version": state["version"], "digest": state["digest"]}

    def receive(self, state):
        if self.settings.role != "secondary":
            raise InventoryError("secondary_required", 403)
        return apply_snapshot(self.path, state)

    def update(self, item_id, payload, mutation_id=None):
        if self.settings.role == "secondary":
            headers = {"X-Mutation-ID": mutation_id} if mutation_id is not None else None
            return self._remote("POST", f"/update/{item_id}", payload, headers)
        with self.lock:
            # Repair any previously committed but unacknowledged version first.
            self._ready()
            validate_update(payload)
            if self.fence is not None:
                self.fence.begin(item_id)
            try:
                result = mutate(self.path, item_id, payload, mutation_id)
            except InventoryError:
                # A rejected transaction did not change stock; still close the fence.
                self._ready()
                raise
            # A crash or failed callback leaves the durable journal for recovery.
            self._ready()
            return result

    def read_rows(self):
        if self.settings.role == "primary":
            with self.lock:
                return self._ready()["books"]

        # Read a transactionally consistent local snapshot, then validate its
        # exact version and content against the primary. Never return stale data.
        local = snapshot(self.path)
        remote = self._remote("GET", "/replica/state")
        if (local["version"], local["digest"]) != (remote.get("version"), remote.get("digest")):
            raise InventoryError("replica_not_current", 503)
        return local["books"]

    def info(self, item_id):
        for row in self.read_rows():
            if row["id"] == item_id:
                return {key: row[key] for key in ("title", "quantity", "price")}
        return None

    def search(self, topic):
        return [{"id": row["id"], "title": row["title"]} for row in self.read_rows()
                if row["topic"].lower() == topic.strip().lower()]
