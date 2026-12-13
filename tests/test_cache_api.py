"""HTTP-facing cache behavior with simulated backend responses."""

from unittest.mock import Mock

import requests

from frontend.app import create_app
from frontend.config import Settings
from frontend.gateway import Gateway


def test_cache_api(monkeypatch):
    calls = []

    def remote(method, url, **kwargs):
        calls.append((method, url))
        response = Mock(status_code=200)
        if method == "GET" and "/info/" in url:
            response.json.return_value = {"title": "Book", "quantity": 5, "price": 30}
        elif method == "GET":
            response.json.return_value = [{"id": 1, "title": "Book"}]
        else:
            response.json.return_value = {"status": "success", "message": "bought book Book"}
        return response

    monkeypatch.setattr(requests, "request", remote)
    settings = Settings("http://catalog:5001", "http://order:5002", cache_capacity=2)
    with create_app(settings).test_client() as client:
        assert client.get("/info/1").headers["X-Cache"] == "MISS"
        assert client.get("/info/1").headers["X-Cache"] == "HIT"
        assert client.get("/info/1?cache=off").headers["X-Cache"] == "BYPASS"
        assert client.get("/info/1", headers={"X-Cache-Bypass": "1"}).headers["X-Cache"] == "BYPASS"
        assert client.post("/purchase/1").status_code == 200
        assert client.post("/purchase/1").status_code == 200
        assert client.get("/search/spring").status_code == 200
        assert client.get("/search/spring").status_code == 200
        stats = client.get("/cache/stats").get_json()
        assert stats["hits"] == 1 and stats["misses"] == 1 and stats["bypasses"] == 2
        assert stats["size"] == 1
        assert client.post("/cache/clear").get_json()["size"] == 0
        assert client.get("/info/1").headers["X-Cache"] == "MISS"
        assert len(calls) == 8


def test_default_cache_disabled(monkeypatch):
    response = Mock(status_code=200)
    response.json.return_value = {"title": "Book", "quantity": 5, "price": 30}
    transport = Mock(return_value=response)
    monkeypatch.setattr(requests, "request", transport)
    gateway = Gateway(Settings("http://catalog:5001", "http://order:5002"))
    with create_app(gateway=gateway).test_client() as client:
        assert client.get("/info/1").headers["X-Cache"] == "DISABLED"
        assert client.get("/info/1").headers["X-Cache"] == "DISABLED"
        assert client.get("/cache/stats").get_json() == {"enabled": False, "size": 0}
        assert transport.call_count == 2
