"""Gateway transport and public endpoint regression tests."""

from unittest.mock import Mock

import pytest
import requests

from frontend.config import Settings
from frontend.gateway import Gateway


@pytest.fixture
def gateway():
    return Gateway(Settings("http://catalog:5001", "http://order:5002", 2))


def mock_response(monkeypatch, status, body):
    response = Mock(status_code=status)
    response.json.return_value = body
    transport = Mock(return_value=response)
    monkeypatch.setattr(requests, "request", transport)
    return transport


def test_search_encodes_topic_and_routes_to_catalog(gateway, monkeypatch):
    books = [{"id": 1, "title": "Book"}]
    transport = mock_response(monkeypatch, 200, books)
    assert gateway.search("distributed systems") == (books, 200)
    transport.assert_called_once_with(
        "GET", "http://catalog:5001/search/distributed%20systems",
        timeout=2, allow_redirects=False,
    )


def test_info_routes_to_catalog(gateway, monkeypatch):
    book = {"title": "Book", "quantity": 3, "price": 50}
    transport = mock_response(monkeypatch, 200, book)
    assert gateway.info(2) == (book, 200)
    transport.assert_called_once_with(
        "GET", "http://catalog:5001/info/2", timeout=2, allow_redirects=False
    )


@pytest.mark.parametrize("method", ["POST", "PUT"])
def test_purchase_routes_to_order(gateway, monkeypatch, method):
    body = {"status": "success", "message": "bought book Book"}
    transport = mock_response(monkeypatch, 200, body)
    assert gateway.purchase(2, method) == (body, 200)
    transport.assert_called_once_with(
        method, "http://order:5002/purchase/2", timeout=2, allow_redirects=False
    )


@pytest.mark.parametrize("status,reason", [(404, "not_found"), (409, "out_of_stock"), (503, "order_state_uncertain")])
def test_backend_error_is_preserved(gateway, monkeypatch, status, reason):
    body = {"status": "fail", "reason": reason}
    mock_response(monkeypatch, status, body)
    assert gateway.purchase(2) == (body, status)


@pytest.mark.parametrize("operation,reason", [
    ("info", "backend_unavailable"),
    ("purchase", "purchase_outcome_uncertain"),
])
def test_timeout_is_not_retried(gateway, monkeypatch, operation, reason):
    transport = Mock(side_effect=requests.Timeout())
    monkeypatch.setattr(requests, "request", transport)
    assert getattr(gateway, operation)(2) == ({"status": "error", "reason": reason}, 502)
    assert transport.call_count == 1


def test_invalid_json(gateway, monkeypatch):
    response = Mock(status_code=200)
    response.json.side_effect = ValueError("invalid JSON")
    monkeypatch.setattr(requests, "request", Mock(return_value=response))
    assert gateway.info(2)[1] == 502


def test_unexpected_response_type(gateway, monkeypatch):
    mock_response(monkeypatch, 200, {"items": []})
    assert gateway.search("distributed systems")[1] == 502


def test_redirect_not_followed(gateway, monkeypatch):
    transport = mock_response(monkeypatch, 302, {})
    assert gateway.purchase(2)[1] == 502
    assert transport.call_count == 1


def test_environment_config(monkeypatch):
    monkeypatch.setenv("CATALOG_URL", "http://catalog:5001/")
    monkeypatch.setenv("ORDER_URL", "http://order:5002/")
    monkeypatch.setenv("FRONTEND_HTTP_TIMEOUT", "40")
    assert Settings.from_env() == Settings("http://catalog:5001", "http://order:5002", 40)


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "bad"])
def test_invalid_timeout(monkeypatch, value):
    monkeypatch.setenv("FRONTEND_HTTP_TIMEOUT", value)
    with pytest.raises(ValueError):
        Settings.from_env()


def test_public_api():
    pytest.importorskip("flask")
    from frontend.app import create_app

    gateway = Mock()
    gateway.search.return_value = ([{"id": 2, "title": "Book"}], 200)
    gateway.info.return_value = ({"title": "Book", "quantity": 3, "price": 50}, 200)
    gateway.purchase.return_value = ({"status": "fail", "reason": "out_of_stock"}, 409)
    with create_app(gateway=gateway).test_client() as client:
        assert client.get("/health").get_json()["service"] == "frontend"
        assert client.get("/search/distributed%20systems").get_json() == [{"id": 2, "title": "Book"}]
        gateway.search.assert_called_once_with("distributed systems")
        assert client.get("/info/2").status_code == 200
        assert client.post("/purchase/2").status_code == 409
        assert client.put("/purchase/2").status_code == 409
        assert client.get("/purchase/2").status_code == 405
        assert client.get("/info/0").status_code == 404
        assert client.post("/purchase/999999999999999999999").status_code == 404
        assert gateway.info.call_count == 1
        assert gateway.purchase.call_count == 2


@pytest.mark.parametrize("key", ["", "has space", "invalid/character", "أ", "x"*101])
def test_invalid_purchase_key_is_not_forwarded(gateway, monkeypatch, key):
    transport = Mock()
    monkeypatch.setattr(requests, "request", transport)
    assert gateway.purchase(2, key=key) == ({"status": "fail", "reason": "invalid_idempotency_key"}, 400)
    transport.assert_not_called()
