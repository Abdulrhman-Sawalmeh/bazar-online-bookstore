"""Check the actual HTTP client contract without requiring a live service."""

from unittest.mock import Mock

import pytest
import requests

from order.catalog_client import CatalogClient, CatalogError


@pytest.fixture
def client():
    return CatalogClient("http://catalog:5001", 2)


def response(monkeypatch, status, body):
    reply = Mock(status_code=status)
    reply.json.return_value = body
    transport = Mock(return_value=reply)
    monkeypatch.setattr(requests, "request", transport)
    return transport


def test_decrement_request(client, monkeypatch):
    book = {"title": "Book", "quantity": 3, "price": 50}
    transport = response(monkeypatch, 200, book)
    assert client.decrement(2) == book
    transport.assert_called_once_with(
        "POST", "http://catalog:5001/update/2",
        json={"quantity_delta": -1}, timeout=2, allow_redirects=False,
    )


@pytest.mark.parametrize("status,reason", [(404, "not_found"), (409, "out_of_stock")])
def test_definitive_failure(client, monkeypatch, status, reason):
    response(monkeypatch, status, {"reason": reason})
    with pytest.raises(CatalogError) as failure:
        client.decrement(2)
    assert failure.value.status == status
    assert failure.value.reason == reason
    assert not failure.value.uncertain


@pytest.mark.parametrize("status", [302, 307, 500, 503])
def test_ambiguous_write_is_not_retried(client, monkeypatch, status):
    transport = response(monkeypatch, status, {})
    with pytest.raises(CatalogError) as failure:
        client.decrement(2)
    assert failure.value.status == 502
    assert failure.value.uncertain
    assert transport.call_count == 1


@pytest.mark.parametrize("body", [
    None, [], {"title": "Book", "quantity": True, "price": 50},
    {"title": "Book", "quantity": -1, "price": 50},
    {"title": "Book", "quantity": 2**63, "price": 50},
    {"title": "Book", "quantity": 1, "price": -1},
    {"title": "", "quantity": 1, "price": 50},
])
def test_invalid_success_response(client, monkeypatch, body):
    response(monkeypatch, 200, body)
    with pytest.raises(CatalogError) as failure:
        client.info(2)
    assert failure.value.reason == "invalid_catalog_response"
    assert not failure.value.uncertain


def test_invalid_json_after_write(client, monkeypatch):
    transport = response(monkeypatch, 200, {})
    transport.return_value.json.side_effect = ValueError("bad JSON")
    with pytest.raises(CatalogError) as failure:
        client.decrement(2)
    assert failure.value.uncertain
    assert transport.call_count == 1


@pytest.mark.parametrize("body", [{}, [], {"reason": None}, {"reason": []}, {"reason": "mutation_id_conflict"}])
def test_conflict_without_confirmed_stock_rejection_is_uncertain(client, monkeypatch, body):
    response(monkeypatch, 409, body)
    with pytest.raises(CatalogError) as failure:
        client.decrement(2, mutation_id="order:test")
    assert failure.value.status == 409
    assert failure.value.uncertain
