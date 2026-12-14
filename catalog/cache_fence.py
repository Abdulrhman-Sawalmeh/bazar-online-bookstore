"""Persist a write fence before sending its begin callback.

A token is never reused for a new mutation. Recovery closes the token only
after the catalog has synchronized its durable state with the secondary.
"""

from uuid import uuid4

import requests

from .db import connect
from .inventory import InventoryError
from .replica_store import transaction


class CacheFence:
    def __init__(self, path, frontend_url, timeout):
        self.path = path
        self.frontend_url = frontend_url.rstrip("/")
        self.timeout = timeout
        with transaction(path) as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS cache_fence_journal (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                item_id INTEGER NOT NULL,
                token TEXT NOT NULL
            )""")

    def pending(self):
        with connect(self.path) as conn:
            row = conn.execute("SELECT item_id,token FROM cache_fence_journal WHERE singleton=1").fetchone()
            return (row["item_id"], row["token"]) if row else None

    def _send(self, item_id, token, phase):
        try:
            response = requests.post(
                f"{self.frontend_url}/cache/invalidate/{item_id}/{phase}",
                json={"token": token}, timeout=self.timeout, allow_redirects=False,
            )
            body = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise InventoryError("cache_invalidation_unavailable", 503) from exc
        expected = "active" if phase == "begin" else "ended"
        if (response.status_code != 200 or not isinstance(body, dict)
                or body.get("item_id") != item_id or body.get("token") != token
                or body.get("state") != expected):
            raise InventoryError("cache_invalidation_unavailable", 503)

    def begin(self, item_id):
        token = uuid4().hex
        with transaction(self.path) as conn:
            conn.execute("INSERT INTO cache_fence_journal VALUES (1,?,?)", (item_id, token))
        self._send(item_id, token, "begin")

    def release_pending(self):
        pending = self.pending()
        if pending is None:
            return
        item_id, token = pending
        self._send(item_id, token, "end")
        with transaction(self.path) as conn:
            conn.execute("DELETE FROM cache_fence_journal WHERE singleton=1 AND token=?", (token,))
