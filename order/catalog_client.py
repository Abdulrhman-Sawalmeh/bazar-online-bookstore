"""HTTP boundary between the order and catalog processes."""

import requests


class CatalogError(Exception):
    def __init__(self, reason, status, uncertain=False):
        super().__init__(reason)
        self.reason = reason
        self.status = status
        self.uncertain = uncertain


class CatalogClient:
    def __init__(self, base_url, timeout=5):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _call(self, method, path, payload=None, mutation_id=None):
        writing = method == "POST"
        options = {"headers": {"X-Mutation-ID": mutation_id}} if mutation_id is not None else {}
        try:
            response = requests.request(
                method, self.base_url + path, json=payload, timeout=self.timeout,
                allow_redirects=False, **options,
            )
        except requests.RequestException as exc:
            # A timed-out write may already have committed. Do not blindly retry it.
            raise CatalogError("catalog_unavailable", 502, uncertain=writing) from exc

        if response.status_code == 404:
            raise CatalogError("not_found", 404)
        if response.status_code == 409:
            try:
                reason = response.json().get("reason", "catalog_conflict")
            except (ValueError, AttributeError):
                reason = "catalog_conflict"
            if not isinstance(reason, str) or not reason:
                reason = "catalog_conflict"
            raise CatalogError(reason, 409, uncertain=writing and reason != "out_of_stock")
        if response.status_code != 200:
            raise CatalogError("catalog_error", 502, uncertain=writing)
        try:
            book = response.json()
            if (
                not isinstance(book, dict)
                or not isinstance(book.get("title"), str)
                or not book["title"]
                or type(book.get("quantity")) is not int
                or not 0 <= book["quantity"] <= 2**63 - 1
                or type(book.get("price")) is not int
                or not 0 <= book["price"] <= 2**63 - 1
            ):
                raise ValueError("Invalid catalog book")
        except (ValueError, TypeError) as exc:
            raise CatalogError("invalid_catalog_response", 502, uncertain=writing) from exc
        return book

    def info(self, item_id):
        return self._call("GET", f"/info/{item_id}")

    def decrement(self, item_id, mutation_id=None):
        return self._call("POST", f"/update/{item_id}", {"quantity_delta": -1}, mutation_id)
