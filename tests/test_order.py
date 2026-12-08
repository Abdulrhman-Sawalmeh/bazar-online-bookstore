"""Order workflow tests with a real SQLite catalog and simulated HTTP failures."""

from concurrent.futures import ThreadPoolExecutor
import sqlite3

import pytest
import requests

from catalog.db import initialize as init_catalog
from catalog.inventory import InventoryError, update_book
from catalog.queries import get_book
from order.catalog_client import CatalogClient, CatalogError
from order.db import connect, initialize, list_orders
from order.purchase import PurchaseError, purchase


class LocalCatalog:
    """Simulate the REST boundary while using actual catalog transactions."""

    def __init__(self, path):
        self.path = path
        init_catalog(path)

    def info(self, item_id):
        book = get_book(self.path, item_id)
        if book is None:
            raise CatalogError("not_found", 404)
        return book

    def decrement(self, item_id):
        try:
            return update_book(self.path, item_id, {"quantity_delta": -1})
        except InventoryError as error:
            raise CatalogError(error.reason, error.status) from error


@pytest.fixture
def services(tmp_path):
    catalog = LocalCatalog(tmp_path / "catalog.db")
    path = tmp_path / "orders.db"
    initialize(path)
    return path, catalog


def test_purchase_and_persistence(services):
    path, catalog = services
    result = purchase(path, catalog, 2)
    assert result["message"] == "bought book RPCs for Noobs"
    assert result["price"] == 50
    assert catalog.info(2)["quantity"] == 4
    initialize(path)
    rows = list_orders(path)
    assert len(rows) == 1
    assert rows[0]["order_id"] == result["order_id"]
    assert rows[0]["status"] == "completed"


def test_missing_book(services):
    path, catalog = services
    with pytest.raises(PurchaseError) as error:
        purchase(path, catalog, 99)
    assert error.value.status == 404
    assert list_orders(path) == []


def test_no_stock(services):
    path, catalog = services
    update_book(catalog.path, 4, {"quantity_delta": -3})
    with pytest.raises(PurchaseError) as error:
        purchase(path, catalog, 4)
    assert error.value.status == 409
    assert list_orders(path) == []


def test_price_at_decrement(services, monkeypatch):
    path, catalog = services
    original = catalog.decrement

    def change_price(item_id):
        update_book(catalog.path, item_id, {"price": 75})
        return original(item_id)

    monkeypatch.setattr(catalog, "decrement", change_price)
    assert purchase(path, catalog, 2)["price"] == 75
    assert list_orders(path)[0]["price"] == 75


def test_concurrent_purchases(services):
    path, catalog = services

    def buy(_):
        try:
            purchase(path, catalog, 2)
            return 200
        except PurchaseError as error:
            return error.status

    with ThreadPoolExecutor(max_workers=12) as pool:
        statuses = list(pool.map(buy, range(12)))
    assert statuses.count(200) == 5
    assert statuses.count(409) == 7
    assert catalog.info(2)["quantity"] == 0
    assert len(list_orders(path)) == 5


def test_uncertain_write_preserves_attempt(services, monkeypatch):
    path, catalog = services
    original = catalog.decrement

    def lose_response(item_id):
        original(item_id)
        raise CatalogError("catalog_unavailable", 502, uncertain=True)

    monkeypatch.setattr(catalog, "decrement", lose_response)
    with pytest.raises(PurchaseError) as error:
        purchase(path, catalog, 2)
    assert error.value.reason == "purchase_outcome_uncertain"
    assert catalog.info(2)["quantity"] == 4
    assert list_orders(path) == []
    with connect(path) as connection:
        row = connection.execute("SELECT * FROM orders").fetchone()
        assert row["status"] == "uncertain"
        assert row["order_id"] == error.value.order_id


def test_local_intent_failure_does_not_decrement(services, monkeypatch):
    path, catalog = services

    def fail(*args):
        raise sqlite3.OperationalError("simulated failure")

    monkeypatch.setattr("order.purchase.begin_order", fail)
    with pytest.raises(sqlite3.Error):
        purchase(path, catalog, 2)
    assert catalog.info(2)["quantity"] == 5


def test_final_log_failure_preserves_pending_intent(services, monkeypatch):
    path, catalog = services

    def fail(*args):
        raise sqlite3.OperationalError("simulated failure")

    monkeypatch.setattr("order.purchase.finish_order", fail)
    with pytest.raises(PurchaseError) as error:
        purchase(path, catalog, 2)
    assert error.value.status == 503
    assert catalog.info(2)["quantity"] == 4
    with connect(path) as connection:
        assert connection.execute("SELECT status FROM orders").fetchone()["status"] == "pending"


@pytest.mark.parametrize("method,uncertain", [("GET", False), ("POST", True)])
def test_network_failure_is_classified(monkeypatch, method, uncertain):
    def fail(*args, **kwargs):
        raise requests.Timeout()

    monkeypatch.setattr(requests, "request", fail)
    client = CatalogClient("http://catalog:5001")
    with pytest.raises(CatalogError) as error:
        client._call(method, "/test")
    assert error.value.status == 502
    assert error.value.uncertain is uncertain


def test_order_http_api(services):
    pytest.importorskip("flask")
    from order.app import create_app

    path, catalog = services
    with create_app(path, catalog).test_client() as client:
        assert client.get("/health").get_json()["service"] == "order"
        response = client.post("/purchase/2")
        assert response.status_code == 200
        assert response.get_json()["message"] == "bought book RPCs for Noobs"
        assert len(client.get("/orders").get_json()) == 1
        assert client.post("/purchase/99").status_code == 404
        assert client.post("/purchase/999999999999999999999").status_code == 404
        assert client.get("/purchase/2").status_code == 405
