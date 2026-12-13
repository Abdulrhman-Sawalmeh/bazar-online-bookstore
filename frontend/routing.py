"""Independent, thread-safe round-robin pools for catalog and order requests."""

from threading import Lock


class RoundRobin:
    def __init__(self, urls):
        self.urls = tuple(urls)
        if not self.urls:
            raise ValueError("At least one backend URL is required")
        self._next = 0
        self._lock = Lock()

    def choose(self):
        with self._lock:
            url = self.urls[self._next]
            self._next = (self._next + 1) % len(self.urls)
            return url
