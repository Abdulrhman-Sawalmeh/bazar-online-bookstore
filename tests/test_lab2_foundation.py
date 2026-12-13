"""Regression coverage for the incremental Lab 2 foundation."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest
import requests

from catalog.app import create_app
from frontend.config import Settings
from frontend.gateway import Gateway
from frontend.routing import RoundRobin


def test_lab2_seed_preserves_existing_inventory(tmp_path):
    path = tmp_path / "catalog.db"
    with create_app(path, include_lab2=False).test_client() as client:
        assert client.get("/info/5").status_code == 404
        assert client.put("/update/2", json={"quantity_delta": -2, "price": 63}).status_code == 200

    with create_app(path, include_lab2=True).test_client() as client:
        assert client.get("/info/2").get_json() == {
            "title": "RPCs for Noobs", "quantity": 3, "price": 63,
        }
        expected = {
            5: "How to finish Project 3 on time",
            6: "Why theory classes are so hard.",
            7: "Spring in the Pioneer Valley",
        }
        for item_id, title in expected.items():
            assert client.get(f"/info/{item_id}").get_json()["title"] == title
        assert client.get("/info/8").status_code == 404
        assert client.put("/update/7", json={"quantity_delta": -1}).status_code == 200

    with create_app(path, include_lab2=True).test_client() as client:
        assert client.get("/info/7").get_json()["quantity"] == 4
        assert [row["id"] for row in client.get("/search/distributed%20systems").get_json()] == [1, 2, 5]
        assert [row["id"] for row in client.get("/search/undergraduate%20school").get_json()] == [3, 4, 6]
        assert [row["id"] for row in client.get("/search/spring").get_json()] == [7]


def test_lab2_environment_switch(tmp_path, monkeypatch):
    monkeypatch.setenv("CATALOG_LAB2", "true")
    with create_app(tmp_path / "catalog.db").test_client() as client:
        assert client.get("/info/7").status_code == 200


def test_round_robin_order():
    pool = RoundRobin(["first", "second"])
    assert [pool.choose() for _ in range(5)] == ["first", "second", "first", "second", "first"]


def test_round_robin_thread_safety():
    pool = RoundRobin(["first", "second"])
    with ThreadPoolExecutor(max_workers=16) as executor:
        counts = Counter(executor.map(lambda _: pool.choose(), range(200)))
    assert counts == {"first": 100, "second": 100}


def test_single_backend_pool():
    pool = RoundRobin(["only"])
    assert [pool.choose() for _ in range(3)] == ["only"] * 3


def test_distinct_pool_configuration(monkeypatch):
    monkeypatch.setenv("CATALOG_URLS", "http://catalog1:5001/, http://catalog2:5001")
    monkeypatch.setenv("ORDER_URLS", "http://order1:5002,http://order2:5002")
    settings = Settings.from_env()
    assert settings.catalog_pool == ("http://catalog1:5001", "http://catalog2:5001")
    assert settings.order_pool == ("http://order1:5002", "http://order2:5002")


@pytest.mark.parametrize("value", ["", "http://first:5001,", "http://first:5001,http://first:5001/"])
def test_reject_invalid_pool(monkeypatch, value):
    monkeypatch.setenv("CATALOG_URLS", value)
    with pytest.raises(ValueError):
        Settings.from_env()


def test_gateway_uses_independent_pools(monkeypatch):
    settings = Settings(
        "http://catalog:5001", "http://order:5002", 2,
        ("http://catalog1:5001", "http://catalog2:5001"),
        ("http://order1:5002", "http://order2:5002"),
    )
    response = Mock(status_code=200)
    response.json.return_value = {}
    transport = Mock(return_value=response)
    monkeypatch.setattr(requests, "request", transport)
    gateway = Gateway(settings)
    gateway.info(2)
    gateway.purchase(2)
    gateway.info(2)
    gateway.purchase(2)
    gateway.info(2)
    assert [call.args[1] for call in transport.call_args_list] == [
        "http://catalog1:5001/info/2",
        "http://order1:5002/purchase/2",
        "http://catalog2:5001/info/2",
        "http://order2:5002/purchase/2",
        "http://catalog1:5001/info/2",
    ]
