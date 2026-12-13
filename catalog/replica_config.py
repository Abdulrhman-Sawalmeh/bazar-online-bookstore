"""Explicit deployment configuration for a fixed-primary replica pair."""

from dataclasses import dataclass
import math
import os
from urllib.parse import urlsplit


@dataclass(frozen=True)
class ReplicaSettings:
    role: str = "standalone"
    peer_url: str = ""
    timeout: float = 10.0

    def __post_init__(self):
        if self.role not in {"standalone", "primary", "secondary"}:
            raise ValueError("Invalid CATALOG_ROLE")
        if not math.isfinite(self.timeout) or self.timeout <= 0:
            raise ValueError("Invalid CATALOG_REPLICA_TIMEOUT")
        if self.role != "standalone":
            parts = urlsplit(self.peer_url)
            if parts.scheme not in {"http", "https"} or not parts.hostname or parts.query or parts.fragment:
                raise ValueError("Replicated catalog requires CATALOG_PEER_URL")

    @classmethod
    def from_env(cls):
        return cls(
            os.getenv("CATALOG_ROLE", "standalone").lower(),
            os.getenv("CATALOG_PEER_URL", "").rstrip("/"),
            float(os.getenv("CATALOG_REPLICA_TIMEOUT", "10")),
        )
