"""Configuration for the single Lab 1 frontend."""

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


@dataclass(frozen=True)
class Settings:
    catalog_url: str
    order_url: str
    timeout: float = 35.0

    @classmethod
    def from_env(cls):
        # The order service makes more than one downstream request.
        timeout = float(os.getenv("FRONTEND_HTTP_TIMEOUT", "35"))
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("FRONTEND_HTTP_TIMEOUT must be finite and positive")
        return cls(
            catalog_url=service_url(os.getenv("CATALOG_URL", "http://127.0.0.1:5001")),
            order_url=service_url(os.getenv("ORDER_URL", "http://127.0.0.1:5002")),
            timeout=timeout,
        )
