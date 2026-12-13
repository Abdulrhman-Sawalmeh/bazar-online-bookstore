"""Real loopback HTTP tests for the fixed-primary catalog pair."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Thread
from unittest.mock import patch

import pytest
import requests
from werkzeug.serving import make_server

from catalog.app import create_app
from catalog.replica_config import ReplicaSettings
from catalog.replica_store import snapshot


@contextmanager
def pair(tmp_path):
    primary_path = tmp_path / "primary.db"
    secondary_path = tmp_path / "secondary.db"
    # Bind both sockets before constructing applications so peer URLs are known.
    primary = make_server("127.0.0.1", 0, None, threaded=True)
    secondary = make_server("127.0.0.1", 0, None, threaded=True)
    p = f"http://127.0.0.1:{primary.server_port}"
    s = f"http://127.0.0.1:{secondary.server_port}"
    servers = [primary, secondary]
    threads = []
    try:
        primary.app = create_app(primary_path, True, ReplicaSettings("primary", s, 5))
        secondary.app = create_app(secondary_path, True, ReplicaSettings("secondary", p, 5))
        for server in servers:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            threads.append(thread)
        assert requests.post(p + "/replica/reconcile", timeout=10).status_code == 200
        yield p, s, primary_path, secondary_path
    finally:
        for server, thread in zip(servers, threads):
            server.shutdown()
            thread.join(timeout=5)
        for server in servers:
            server.server_close()


def test_sync_updates_from_either_replica(tmp_path):
    with pair(tmp_path) as (p, s, pp, sp):
        reply = requests.put(s + "/update/2", json={"quantity_delta": -1, "price": 70}, timeout=15)
        assert reply.status_code == 200
        assert requests.get(p + "/info/2", timeout=10).json() == requests.get(s + "/info/2", timeout=10).json()
        state = snapshot(pp)
        assert state["version"] == state["acknowledged"] == snapshot(sp)["version"] == 1
        assert state["books"] == snapshot(sp)["books"]
        assert reply.json()["quantity"] == 4


def test_concurrent_writes_never_oversell(tmp_path):
    with pair(tmp_path) as (p, s, pp, sp):
        def buy(index):
            return requests.post(
                (p if index % 2 == 0 else s) + "/update/4",
                json={"quantity_delta": -1}, timeout=30,
            ).status_code
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(buy, range(8)))
        assert sorted(results) == [200] * 3 + [409] * 5
        assert requests.get(p + "/info/4", timeout=10).json()["quantity"] == 0
        assert snapshot(pp)["books"] == snapshot(sp)["books"]
        assert snapshot(pp)["version"] == snapshot(sp)["version"] == 3


def test_duplicate_mutation_does_not_decrement_twice(tmp_path):
    with pair(tmp_path) as (p, s, pp, sp):
        headers = {"X-Mutation-ID": "order-123"}
        for base in (p, s):
            assert requests.post(base + "/update/2", json={"quantity_delta": -1}, headers=headers, timeout=15).status_code == 200
        assert requests.get(s + "/info/2", timeout=10).json()["quantity"] == 4
        assert snapshot(pp)["version"] == snapshot(sp)["version"] == 1
        assert requests.post(p + "/update/2", json={"quantity_delta": -2}, headers=headers, timeout=15).status_code == 409


def test_failed_sync_blocks_stale_reads_and_recovers(tmp_path):
    with pair(tmp_path) as (p, s, pp, sp):
        original = requests.request

        def interrupted(method, url, *args, **kwargs):
            if url == s + "/replica/snapshot":
                raise requests.ConnectionError("simulated secondary outage")
            return original(method, url, *args, **kwargs)

        headers = {"X-Mutation-ID": "recoverable-order"}
        with patch("catalog.replica.requests.request", side_effect=interrupted):
            response = requests.post(p + "/update/2", json={"quantity_delta": -1}, headers=headers, timeout=15)
            assert response.status_code == 503
            assert response.json()["reason"] == "replication_pending"
            assert snapshot(pp)["version"] == 1
            assert snapshot(pp)["acknowledged"] == 0
            assert snapshot(sp)["version"] == 0
            assert requests.get(p + "/info/2", timeout=10).status_code == 503
            assert requests.get(s + "/info/2", timeout=10).status_code == 503

        # Retry the same mutation ID after connectivity is restored.
        assert requests.post(p + "/update/2", json={"quantity_delta": -1}, headers=headers, timeout=15).status_code == 200
        assert requests.get(s + "/info/2", timeout=10).json()["quantity"] == 4
        assert snapshot(pp)["version"] == snapshot(sp)["version"] == 1


def test_snapshot_retries_and_old_versions(tmp_path):
    with pair(tmp_path) as (p, s, pp, sp):
        old = snapshot(pp)
        assert requests.post(p + "/update/2", json={"price": 90}, timeout=15).status_code == 200
        current = snapshot(pp)
        assert requests.post(s + "/replica/snapshot", json=current, timeout=10).status_code == 200
        assert requests.post(s + "/replica/snapshot", json=old, timeout=10).status_code == 409
        assert snapshot(sp)["books"] == current["books"]


def test_role_validation():
    with pytest.raises(ValueError):
        ReplicaSettings("primary")
    with pytest.raises(ValueError):
        ReplicaSettings("unknown")
