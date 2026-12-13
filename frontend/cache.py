"""Bounded in-memory LRU for book lookups, with generation-based write fencing."""

from collections import OrderedDict
from threading import RLock


class ReadCache:
    def __init__(self, capacity):
        if type(capacity) is not int or capacity <= 0:
            raise ValueError("Cache capacity must be a positive integer")
        self.capacity = capacity
        self._entries = OrderedDict()
        self._lock = RLock()
        self._generation = 0
        self._writers = {}
        self._counts = dict(hits=0, misses=0, bypasses=0, blocked=0,
                            invalidations=0, evictions=0, discarded_fills=0)

    def begin_write(self, item_id, token):
        """Evict and fence before a mutation. Repeated begins are harmless."""
        with self._lock:
            tokens = self._writers.setdefault(item_id, set())
            if token in tokens:
                return
            tokens.add(token)
            self._generation += 1
            self._entries.pop(item_id, None)
            self._counts["invalidations"] += 1

    def end_write(self, item_id, token):
        """Release only the matching fence after the writer is safe."""
        with self._lock:
            tokens = self._writers.get(item_id)
            if not tokens or token not in tokens:
                return
            tokens.remove(token)
            if not tokens:
                del self._writers[item_id]
            self._generation += 1
            self._entries.pop(item_id, None)

    def clear(self):
        """Drop entries and invalidate outstanding fills, not active writers."""
        with self._lock:
            self._entries.clear()
            self._generation += 1

    def stats(self):
        with self._lock:
            return {**self._counts, "enabled": True, "size": len(self._entries),
                    "capacity": self.capacity, "fenced_items": len(self._writers)}

    @staticmethod
    def _valid_book(body):
        return (isinstance(body, dict)
                and isinstance(body.get("title"), str) and bool(body["title"])
                and type(body.get("quantity")) is int and 0 <= body["quantity"] <= 2**63 - 1
                and type(body.get("price")) is int and 0 <= body["price"] <= 2**63 - 1)

    def lookup(self, item_id, load, bypass=False):
        """Return (JSON body, HTTP status, cache disposition).

        Never hold the cache lock across network I/O. A write or clear that
        overlaps a miss advances the generation and prevents an old fill.
        """
        with self._lock:
            blocked = item_id in self._writers
            generation = self._generation
            if bypass:
                self._counts["bypasses"] += 1
                disposition = "BYPASS"
            elif blocked:
                self._counts["blocked"] += 1
                disposition = "BLOCKED"
            elif item_id in self._entries:
                self._counts["hits"] += 1
                self._entries.move_to_end(item_id)
                return dict(self._entries[item_id]), 200, "HIT"
            else:
                self._counts["misses"] += 1
                disposition = "MISS"

        body, status = load()
        if disposition == "MISS" and status == 200 and self._valid_book(body):
            with self._lock:
                if generation == self._generation and item_id not in self._writers:
                    # Only retain the fields required by the lookup contract.
                    self._entries[item_id] = {k: body[k] for k in ("title", "quantity", "price")}
                    self._entries.move_to_end(item_id)
                    if len(self._entries) > self.capacity:
                        self._entries.popitem(last=False)
                        self._counts["evictions"] += 1
                else:
                    self._counts["discarded_fills"] += 1
        return body, status, disposition
