"""Order replication integration tests using independent SQLite databases."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Thread
from unittest.mock import patch

import requests
from werkzeug.serving import make_server

from catalog.app import create_app as catalog_app
from catalog.replica_config import ReplicaSettings as CatalogSettings
from catalog.replica_store import snapshot as catalog_snapshot
from order.app import create_app as order_app
from order.catalog_client import CatalogClient
from order.replica_config import ReplicaSettings as OrderSettings
from order.replica_store import snapshot


@contextmanager
def stack(path):
    servers = [make_server("127.0.0.1", 0, None, threaded=True) for _ in range(4)]
    c1, c2, o1, o2 = [f"http://127.0.0.1:{server.server_port}" for server in servers]
    cp, cs, op, os = [path / name for name in ("c1.db", "c2.db", "o1.db", "o2.db")]
    threads = []
    try:
        servers[0].app = catalog_app(cp, True, CatalogSettings("primary", c2, 5))
        servers[1].app = catalog_app(cs, True, CatalogSettings("secondary", c1, 5))
        servers[2].app = order_app(op, CatalogClient(c1, 10), OrderSettings("primary", o2, 15))
        servers[3].app = order_app(os, CatalogClient(c2, 10), OrderSettings("secondary", o1, 15))
        for server in servers:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            threads.append(thread)
        for base in (c1, o1):
            assert requests.post(base + "/replica/reconcile", timeout=15).status_code == 200
        yield c1, c2, o1, o2, cp, cs, op, os
    finally:
        for server, thread in zip(servers, threads):
            server.shutdown()
            thread.join(timeout=5)
        for server in servers:
            server.server_close()


def buy(base, item, key):
    return requests.post(f"{base}/purchase/{item}", headers={"Idempotency-Key": key}, timeout=40)


def assert_synced(cp, cs, op, os):
    assert catalog_snapshot(cp)["books"] == catalog_snapshot(cs)["books"]
    assert snapshot(op)["orders"] == snapshot(os)["orders"]
    assert snapshot(op)["version"] == snapshot(os)["version"]


def test_purchase_and_duplicate_across_replicas(tmp_path):
    with stack(tmp_path) as (c1, c2, o1, o2, cp, cs, op, os):
        first = buy(o2, 2, "request-1")
        second = buy(o1, 2, "request-1")
        assert first.status_code == second.status_code == 200
        assert first.json() == second.json()
        assert buy(o2, 3, "request-1").status_code == 409
        assert requests.get(c2 + "/info/2", timeout=10).json()["quantity"] == 4
        assert requests.get(o1 + "/orders", timeout=10).json() == requests.get(o2 + "/orders", timeout=10).json()
        assert len(snapshot(op)["orders"]) == 1
        assert_synced(cp, cs, op, os)


def test_concurrent_purchases_through_both_replicas(tmp_path):
    with stack(tmp_path) as (c1, c2, o1, o2, cp, cs, op, os):
        with ThreadPoolExecutor(max_workers=8) as pool:
            replies = list(pool.map(lambda i: buy(o1 if i % 2 else o2, 4, f"request-{i}"), range(8)))
        assert sorted(reply.status_code for reply in replies) == [200] * 3 + [409] * 5
        assert requests.get(c1 + "/info/4", timeout=10).json()["quantity"] == 0
        assert len(requests.get(o2 + "/orders", timeout=10).json()) == 3
        assert_synced(cp, cs, op, os)


def test_lost_catalog_response_recovered_without_double_decrement(tmp_path):
    with stack(tmp_path) as (c1, c2, o1, o2, cp, cs, op, os):
        original = requests.request

        def lose_response(method, url, *args, **kwargs):
            result = original(method, url, *args, **kwargs)
            if method == "POST" and url == c1 + "/update/2":
                raise requests.Timeout("reply lost after catalog commit")
            return result

        with patch("order.catalog_client.requests.request", side_effect=lose_response):
            reply = buy(o1, 2, "lost-response")
            assert reply.status_code == 503
            assert reply.json()["order_id"] == "lost-response"
            assert snapshot(op)["orders"][0]["status"] == "pending"
            assert catalog_snapshot(cp)["books"][1]["quantity"] == 4
        assert buy(o2, 2, "lost-response").status_code == 200
        assert requests.get(c2 + "/info/2", timeout=10).json()["quantity"] == 4
        assert_synced(cp, cs, op, os)


def test_intent_replication_failure_prevents_stock_write(tmp_path):
    with stack(tmp_path) as (c1, c2, o1, o2, cp, cs, op, os):
        original = requests.request

        def fail_sync(method, url, *args, **kwargs):
            if url == o2 + "/replica/snapshot":
                raise requests.ConnectionError("secondary offline")
            return original(method, url, *args, **kwargs)

        with patch("order.replica.requests.request", side_effect=fail_sync):
            reply = buy(o1, 2, "pending-intent")
            assert reply.status_code == 503
            assert catalog_snapshot(cp)["books"][1]["quantity"] == 5
            assert requests.get(o2 + "/orders", timeout=10).status_code == 503
        assert buy(o2, 2, "pending-intent").status_code == 200
        assert requests.get(c1 + "/info/2", timeout=10).json()["quantity"] == 4
        assert_synced(cp, cs, op, os)


def test_completion_replication_failure_retries_without_stock_write(tmp_path):
    with stack(tmp_path) as (c1, c2, o1, o2, cp, cs, op, os):
        original = requests.request

        def fail_completion(method, url, *args, **kwargs):
            if url == o2 + "/replica/snapshot" and any(
                row["status"] == "completed" for row in kwargs["json"]["orders"]
            ):
                raise requests.ConnectionError("secondary offline")
            return original(method, url, *args, **kwargs)

        with patch("order.replica.requests.request", side_effect=fail_completion):
            assert buy(o1, 2, "pending-sync").status_code == 503
            assert catalog_snapshot(cp)["books"][1]["quantity"] == 4
            assert snapshot(op)["orders"][0]["status"] == "completed"
            assert snapshot(os)["orders"][0]["status"] == "pending"
        assert buy(o2, 2, "pending-sync").status_code == 200
        assert requests.get(c2 + "/info/2", timeout=10).json()["quantity"] == 4
        assert_synced(cp, cs, op, os)


def test_rejected_order_key_remains_rejected_after_restock(tmp_path):
    with stack(tmp_path) as (c1, c2, o1, o2, cp, cs, op, os):
        assert requests.post(c1 + "/update/4", json={"quantity_delta": -3}, timeout=10).status_code == 200
        assert buy(o1, 4, "sold-out").status_code == 409
        assert requests.post(c1 + "/update/4", json={"quantity_delta": 2}, timeout=10).status_code == 200
        assert buy(o2, 4, "sold-out").status_code == 409
        assert requests.get(c2 + "/info/4", timeout=10).json()["quantity"] == 2
        assert buy(o2, 4, "new-attempt").status_code == 200
        assert_synced(cp, cs, op, os)


def test_lost_rejection_reply_remains_rejected_after_restock(tmp_path):
    with stack(tmp_path) as (c1, c2, o1, o2, cp, cs, op, os):
        assert requests.post(c1 + "/update/4", json={"quantity_delta": -3}, timeout=10).status_code == 200
        original = requests.request

        def lose_rejection(method, url, *args, **kwargs):
            reply = original(method, url, *args, **kwargs)
            if method == "POST" and url == c1 + "/update/4":
                assert reply.status_code == 409
                raise requests.Timeout("stock rejection reply lost")
            return reply

        with patch("order.catalog_client.requests.request", side_effect=lose_rejection):
            response = buy(o1, 4, "lost-rejection")
            assert response.status_code == 503
            assert snapshot(op)["orders"][0]["status"] == "pending"

        assert requests.post(c1 + "/update/4", json={"quantity_delta": 2}, timeout=10).status_code == 200
        # Same logical attempt cannot turn into a new purchase after restocking.
        assert buy(o2, 4, "lost-rejection").status_code == 409
        assert buy(o1, 4, "lost-rejection").status_code == 409
        assert requests.get(c2 + "/info/4", timeout=10).json()["quantity"] == 2
        assert snapshot(op)["orders"][0]["status"] == "rejected"
        assert buy(o2, 4, "fresh-attempt").status_code == 200
        assert requests.get(c2 + "/info/4", timeout=10).json()["quantity"] == 1
        assert_synced(cp, cs, op, os)


def test_malformed_order_snapshot_is_rejected_without_changes(tmp_path):
    with stack(tmp_path) as (c1, c2, o1, o2, cp, cs, op, os):
        assert buy(o1, 2, "valid-order").status_code == 200
        original = snapshot(os)
        malformed = snapshot(op)
        malformed["orders"][0]["status"] = []
        response = requests.post(o2 + "/replica/snapshot", json=malformed, timeout=10)
        assert response.status_code == 400
        assert response.json()["reason"] == "invalid_order_snapshot"
        assert snapshot(os) == original
