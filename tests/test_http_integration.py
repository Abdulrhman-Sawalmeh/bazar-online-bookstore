"""End-to-end HTTP integration with real SQLite files and three servers."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from threading import Thread

import pytest
import requests
from werkzeug.serving import make_server

from catalog.app import create_app as create_catalog
from frontend.app import create_app as create_frontend
from frontend.config import Settings
from order.app import create_app as create_order
from order.catalog_client import CatalogClient


@contextmanager
def serve(app):
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


@contextmanager
def stack(path):
    with ExitStack() as servers:
        catalog = servers.enter_context(serve(create_catalog(path / "catalog.db")))
        order = servers.enter_context(serve(create_order(
            path / "orders.db", CatalogClient(catalog, 15)
        )))
        frontend = servers.enter_context(serve(create_frontend(Settings(catalog, order, 35))))
        yield frontend, catalog, order


def test_purchase_restock_and_restart(tmp_path):
    with stack(tmp_path) as (front, catalog, order):
        assert requests.get(front + "/search/distributed%20systems", timeout=5).json() == [
            {"id": 1, "title": "How to get a good grade in DOS in 40 minutes a day"},
            {"id": 2, "title": "RPCs for Noobs"},
        ]
        assert len(requests.get(front + "/search/undergraduate%20school", timeout=5).json()) == 2
        assert requests.get(front + "/info/2", timeout=5).json()["quantity"] == 5
        buy = requests.post(front + "/purchase/2", timeout=40)
        assert buy.status_code == 200
        purchase = buy.json()
        assert purchase["message"] == "bought book RPCs for Noobs"
        assert requests.get(front + "/info/2", timeout=5).json()["quantity"] == 4
        assert requests.put(catalog + "/update/2", json={"quantity_delta": 2, "price": 60}, timeout=15).status_code == 200
        assert requests.get(front + "/info/99", timeout=5).status_code == 404
        assert requests.post(front + "/purchase/99", timeout=40).status_code == 404
        assert len(requests.get(order + "/orders", timeout=5).json()) == 1

    with stack(tmp_path) as (front, _, order):
        assert requests.get(front + "/info/2", timeout=5).json() == {
            "title": "RPCs for Noobs", "quantity": 6, "price": 60
        }
        assert requests.get(order + "/orders", timeout=5).json()[0]["order_id"] == purchase["order_id"]


def test_concurrent_http_purchases(tmp_path):
    with stack(tmp_path) as (front, _, order):
        def buy(_):
            return requests.post(front + "/purchase/4", timeout=40).status_code

        with ThreadPoolExecutor(max_workers=8) as pool:
            statuses = list(pool.map(buy, range(8)))
        assert sorted(statuses) == [200] * 3 + [409] * 5
        assert requests.get(front + "/info/4", timeout=5).json()["quantity"] == 0
        rows = requests.get(order + "/orders", timeout=5).json()
        assert len(rows) == 3
        assert len({row["order_id"] for row in rows}) == 3


def test_backend_unavailable_is_json(tmp_path):
    with serve(create_catalog(tmp_path / "catalog.db")) as catalog:
        with serve(create_order(tmp_path / "orders.db", CatalogClient(catalog))) as order:
            settings = Settings(catalog, order, 2)
        # The order server has stopped; the catalog is still available.
        with serve(create_frontend(settings)) as front:
            reply = requests.post(front + "/purchase/2", timeout=5)
            assert reply.status_code == 502
            assert reply.json()["reason"] == "purchase_outcome_uncertain"
            assert requests.get(front + "/info/2", timeout=5).json()["quantity"] == 5
