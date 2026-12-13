"""Configuration for the order replica pair."""

from dataclasses import dataclass
import math
import os
from urllib.parse import urlsplit


@dataclass(frozen=True)
class ReplicaSettings:
    role: str = "standalone"
    peer_url: str = ""
    timeout: float = 15.0

    def __post_init__(self):
        if self.role not in {"standalone", "primary", "secondary"}:
            raise ValueError("Invalid ORDER_ROLE")
        if not math.isfinite(self.timeout) or self.timeout <= 0:
            raise ValueError("Invalid ORDER_REPLICA_TIMEOUT")
        if self.role != "standalone":
            parts = urlsplit(self.peer_url)
            if parts.scheme not in {"http", "https"} or not parts.hostname or parts.query or parts.fragment:
                raise ValueError("Replicated order requires ORDER_PEER_URL")

    @classmethod
    def from_env(cls):
        return cls(
            os.getenv("ORDER_ROLE", "standalone").lower(),
            os.getenv("ORDER_PEER_URL", "").rstrip("/"),
            float(os.getenv("ORDER_REPLICA_TIMEOUT", "15")),
        )
