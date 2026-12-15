"""REST transport with bounded requests and no automatic write retries."""

import re
from urllib.parse import quote
from uuid import uuid4

import requests

from .routing import RoundRobin
from .cache import ReadCache
from .fences import FenceRegistry


class Gateway:
    def __init__(self, settings):
        self.settings = settings
        self.catalog = RoundRobin(settings.catalog_pool)
        self.order = RoundRobin(settings.order_pool)
        self.cache = ReadCache(settings.cache_capacity) if settings.cache_capacity else None
        self.fences = FenceRegistry(settings.fence_db, self.cache) if settings.fence_db else None

    def _forward(self, method, url, expected, key=None):
        writing = method != "GET"
        options = {"headers": {"Idempotency-Key": key}} if key is not None else {}
        try:
            response = requests.request(
                method, url, timeout=self.settings.timeout, allow_redirects=False, **options
            )
        except requests.RequestException:
            # The order service may have committed even when its reply is lost.
            return {
                "status": "error",
                "reason": "purchase_outcome_uncertain" if writing else "backend_unavailable",
                **({"order_id": key} if key is not None else {}),
            }, 502

        try:
            body = response.json()
        except ValueError:
            body = None

        status = response.status_code
        if (
            (status == 200 and isinstance(body, expected))
            or (400 <= status <= 599 and isinstance(body, dict))
        ):
            if writing and key is not None and status >= 500:
                body = {**body, "order_id": key}
            return body, status

        return {
            "status": "error",
            "reason": "purchase_outcome_uncertain" if writing else "invalid_backend_response",
            **({"order_id": key} if key is not None else {}),
        }, 502

    def search(self, topic):
        encoded = quote(topic, safe="")
        return self._forward("GET", f"{self.catalog.choose()}/search/{encoded}", list)

    def info_with_cache(self, item_id, bypass=False):
        def load():
            return self._forward("GET", f"{self.catalog.choose()}/info/{item_id}", dict)

        if self.cache is None:
            body, status = load()
            return body, status, "DISABLED"
        return self.cache.lookup(item_id, load, bypass=bypass)

    def info(self, item_id):
        body, status, _ = self.info_with_cache(item_id)
        return body, status

    def cache_stats(self):
        return self.cache.stats() if self.cache is not None else {"enabled": False, "size": 0}

    def clear_cache(self):
        if self.cache is not None:
            self.cache.clear()
        return self.cache_stats()

    def purchase(self, item_id, method="POST", key=None):
        if key is not None and (not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", key)):
            return {"status": "fail", "reason": "invalid_idempotency_key"}, 400
        if key is None and len(self.settings.order_pool) > 1:
            key = str(uuid4())
        return self._forward(method, f"{self.order.choose()}/purchase/{item_id}", dict, key)
