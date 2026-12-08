"""Catalog acceptance checks using independent temporary SQLite databases."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from catalog.app import create_app


@pytest.fixture
def app(tmp_path):
    instance = create_app(tmp_path / "catalog.db")
    instance.config["TESTING"] = True
    return instance


def test_health(app):
    with app.test_client() as client:
        assert client.get("/health").get_json() == {"status": "ok", "service": "catalog"}


def test_search_returns_exact_four_books(app):
    with app.test_client() as client:
        distributed = client.get("/search/distributed%20systems").get_json()
        undergraduate = client.get("/search/undergraduate%20school").get_json()
        assert distributed == [
            {"id": 1, "title": "How to get a good grade in DOS in 40 minutes a day"},
            {"id": 2, "title": "RPCs for Noobs"},
        ]
        assert undergraduate == [
            {"id": 3, "title": "Xen and the Art of Surviving Undergraduate School"},
            {"id": 4, "title": "Cooking for the Impatient Undergrad"},
        ]
        assert client.get("/search/Distributed%20Systems").get_json() == distributed
        assert client.get("/search/unknown").get_json() == []
        assert client.get("/info/5").status_code == 404


def test_item_details(app):
    with app.test_client() as client:
        response = client.get("/info/2")
        assert response.status_code == 200
        assert response.get_json() == {"title": "RPCs for Noobs", "quantity": 5, "price": 50}


@pytest.mark.parametrize("path", ["/info/0", "/info/99", "/info/999999999999999999999"])
def test_missing_item(app, path):
    with app.test_client() as client:
        response = client.get(path)
        assert response.status_code == 404
        assert response.get_json()["reason"] == "not_found"


def test_stock_and_price_updates(app):
    with app.test_client() as client:
        response = client.post("/update/2", json={"quantity_delta": -1})
        assert response.status_code == 200
        assert response.get_json()["quantity"] == 4
        response = client.put("/update/2", json={"quantity_delta": 3, "price": 60})
        assert response.status_code == 200
        assert client.get("/info/2").get_json() == {
            "title": "RPCs for Noobs", "quantity": 7, "price": 60
        }
        assert client.post("/update/99", json={"price": 20}).status_code == 404


@pytest.mark.parametrize("payload", [
    {}, [], {"quantity_delta": True}, {"quantity_delta": 1.5},
    {"quantity_delta": 2**63}, {"price": -1}, {"price": False},
    {"price": "50"}, {"unknown": 1}, {"price": 2**63},
])
def test_invalid_update(app, payload):
    with app.test_client() as client:
        response = client.post("/update/2", json=payload)
        assert response.status_code == 400
        assert client.get("/info/2").get_json()["quantity"] == 5


def test_malformed_json(app):
    with app.test_client() as client:
        response = client.post("/update/2", data="{", content_type="application/json")
        assert response.status_code == 400


def test_insufficient_stock_rolls_back_entire_update(app):
    with app.test_client() as client:
        response = client.post("/update/2", json={"quantity_delta": -6, "price": 1})
        assert response.status_code == 409
        assert response.get_json()["reason"] == "out_of_stock"
        assert client.get("/info/2").get_json() == {
            "title": "RPCs for Noobs", "quantity": 5, "price": 50
        }


def test_persistence_after_app_restart(tmp_path):
    path = tmp_path / "catalog.db"
    with create_app(path).test_client() as client:
        assert client.post("/update/2", json={"quantity_delta": -2, "price": 60}).status_code == 200
    with create_app(path).test_client() as client:
        assert client.get("/info/2").get_json() == {
            "title": "RPCs for Noobs", "quantity": 3, "price": 60
        }


def test_concurrent_stock_updates_do_not_oversell(app):
    def decrement(_):
        with app.test_client() as client:
            return client.post("/update/2", json={"quantity_delta": -1}).status_code

    with ThreadPoolExecutor(max_workers=12) as pool:
        statuses = list(pool.map(decrement, range(12)))

    assert statuses.count(200) == 5
    assert statuses.count(409) == 7
    with app.test_client() as client:
        assert client.get("/info/2").get_json()["quantity"] == 0
