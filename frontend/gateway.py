"""REST transport with bounded requests and no automatic write retries."""

from urllib.parse import quote

import requests

from .routing import RoundRobin


class Gateway:
    def __init__(self, settings):
        self.settings = settings
        self.catalog = RoundRobin(settings.catalog_pool)
        self.order = RoundRobin(settings.order_pool)

    def _forward(self, method, url, expected):
        writing = method != "GET"
        try:
            response = requests.request(
                method, url, timeout=self.settings.timeout, allow_redirects=False
            )
        except requests.RequestException:
            # The order service may have committed even when its reply is lost.
            return {
                "status": "error",
                "reason": "purchase_outcome_uncertain" if writing else "backend_unavailable",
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
            return body, status

        return {
            "status": "error",
            "reason": "purchase_outcome_uncertain" if writing else "invalid_backend_response",
        }, 502

    def search(self, topic):
        encoded = quote(topic, safe="")
        return self._forward("GET", f"{self.catalog.choose()}/search/{encoded}", list)

    def info(self, item_id):
        return self._forward("GET", f"{self.catalog.choose()}/info/{item_id}", dict)

    def purchase(self, item_id, method="POST"):
        return self._forward(method, f"{self.order.choose()}/purchase/{item_id}", dict)
