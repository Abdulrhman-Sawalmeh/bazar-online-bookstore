"""Configuration for the single frontend and its backend replica pools."""

from dataclasses import dataclass
import math
import os
from urllib.parse import urlsplit


def service_url(value):
    url = value.rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.query or parts.fragment:
        raise ValueError("Backend URL must be an HTTP(S) service URL")
    return url


def replica_urls(raw):
    if raw is None:
        return ()
    values = tuple(service_url(part.strip()) for part in raw.split(","))
    if len(set(values)) != len(values):
        raise ValueError("Replica URLs must be distinct")
    return values


@dataclass(frozen=True)
class Settings:
    catalog_url: str
    order_url: str
    timeout: float = 35.0
    catalog_replicas: tuple[str, ...] = ()
    order_replicas: tuple[str, ...] = ()
    cache_capacity: int = 0
    fence_db: str = ""

    def __post_init__(self):
        if type(self.cache_capacity) is not int or not 0 <= self.cache_capacity <= 10000:
            raise ValueError("FRONTEND_CACHE_CAPACITY must be between 0 and 10000")

    @property
    def catalog_pool(self):
        return self.catalog_replicas or (self.catalog_url,)

    @property
    def order_pool(self):
        return self.order_replicas or (self.order_url,)

    @classmethod
    def from_env(cls):
        # The order service makes more than one downstream request.
        timeout = float(os.getenv("FRONTEND_HTTP_TIMEOUT", "35"))
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("FRONTEND_HTTP_TIMEOUT must be finite and positive")
        capacity = int(os.getenv("FRONTEND_CACHE_CAPACITY", "0"))
        fence_db = os.getenv("FRONTEND_FENCE_DB", "")
        if capacity and not fence_db:
            raise ValueError("Enabled cache requires FRONTEND_FENCE_DB")
        return cls(
            catalog_url=service_url(os.getenv("CATALOG_URL", "http://127.0.0.1:5001")),
            order_url=service_url(os.getenv("ORDER_URL", "http://127.0.0.1:5002")),
            timeout=timeout,
            catalog_replicas=replica_urls(os.getenv("CATALOG_URLS")),
            order_replicas=replica_urls(os.getenv("ORDER_URLS")),
            cache_capacity=capacity,
            fence_db=fence_db,
        )
