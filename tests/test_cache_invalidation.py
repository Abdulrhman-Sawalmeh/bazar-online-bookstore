"""End-to-end cache invalidation over real HTTP, including recovery."""

from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Thread
from unittest.mock import patch

import requests
from werkzeug.serving import make_server

from catalog.app import create_app as catalog_app
from catalog.replica_config import ReplicaSettings as CatalogSettings
from catalog.replica_store import snapshot
from frontend.app import create_app as frontend_app
from frontend.config import Settings
from order.app import create_app as order_app
from order.catalog_client import CatalogClient
from order.replica_config import ReplicaSettings as OrderSettings


@contextmanager
def stack(path):
    servers = [make_server("127.0.0.1", 0, None, threaded=True) for _ in range(5)]
    c1, c2, o1, o2, front = [f"http://127.0.0.1:{s.server_port}" for s in servers]
    cp, cs = path / "c1.db", path / "c2.db"
    front_settings = Settings(c1, o1, 30, (c1,c2), (o1,o2), 8, str(path / "fences.db"))
    threads = []
    try:
        servers[0].app = catalog_app(cp, True, CatalogSettings("primary", c2, 5, front))
        servers[1].app = catalog_app(cs, True, CatalogSettings("secondary", c1, 5))
        servers[2].app = order_app(path / "o1.db", CatalogClient(c1, 15), OrderSettings("primary", o2, 25))
        servers[3].app = order_app(path / "o2.db", CatalogClient(c2, 15), OrderSettings("secondary", o1, 25))
        servers[4].app = frontend_app(front_settings)
        for server in servers:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            threads.append(thread)
        for base in (c1,o1):
            assert requests.post(base + "/replica/reconcile", timeout=15).status_code == 200
        yield front,c1,c2,cp,servers,front_settings
    finally:
        for server, thread in zip(servers, threads):
            server.shutdown()
            thread.join(timeout=5)
        for server in servers:
            server.server_close()


def info(front, item=2):
    return requests.get(f"{front}/info/{item}", timeout=35)


def update(base, payload, item=2):
    return requests.post(f"{base}/update/{item}", json=payload, timeout=30)


def test_purchase_and_secondary_update_evict_cached_book(tmp_path):
    with stack(tmp_path) as (front,c1,c2,cp,servers,settings):
        assert info(front).headers["X-Cache"] == "MISS"
        assert info(front).headers["X-Cache"] == "HIT"
        assert requests.post(front+"/purchase/2", headers={"Idempotency-Key":"cache-order"}, timeout=40).status_code == 200
        reply = info(front)
        assert reply.headers["X-Cache"] == "MISS" and reply.json()["quantity"] == 4
        assert info(front).headers["X-Cache"] == "HIT"
        assert update(c2, {"quantity_delta":2,"price":75}).status_code == 200
        reply = info(front)
        assert reply.headers["X-Cache"] == "MISS"
        assert reply.json()["quantity"] == 6 and reply.json()["price"] == 75
        assert info(front).headers["X-Cache"] == "HIT"


def test_begin_failure_never_mutates_catalog(tmp_path):
    with stack(tmp_path) as (front,c1,c2,cp,servers,settings):
        assert info(front).status_code == 200
        original = requests.post
        def fail_begin(url,*args,**kwargs):
            if url == front+"/cache/invalidate/2/begin":
                raise requests.ConnectionError("frontend unavailable")
            return original(url,*args,**kwargs)
        with patch("catalog.cache_fence.requests.post", side_effect=fail_begin):
            assert update(c1,{"quantity_delta":-1}).status_code == 503
        assert snapshot(cp)["books"][1]["quantity"] == 5
        assert info(front).json()["quantity"] == 5
        assert update(c1,{"quantity_delta":-1}).status_code == 200
        assert info(front).json()["quantity"] == 4


def test_end_failure_and_frontend_restart_keep_fence(tmp_path):
    with stack(tmp_path) as (front,c1,c2,cp,servers,settings):
        assert info(front).status_code == 200
        original = requests.post
        def fail_end(url,*args,**kwargs):
            if url == front+"/cache/invalidate/2/end":
                raise requests.Timeout("end acknowledgement lost")
            return original(url,*args,**kwargs)
        with patch("catalog.cache_fence.requests.post", side_effect=fail_end):
            assert update(c1,{"quantity_delta":-1}).status_code == 503
            assert snapshot(cp)["books"][1]["quantity"] == 4
            # Recreate the frontend application, preserving its durable registry.
            servers[4].app = frontend_app(settings)
            stats = requests.get(front+"/cache/stats",timeout=5).json()
            assert stats["fenced_items"] == 1 and stats["size"] == 0
            reply = info(front)
            assert reply.status_code != 200 and reply.headers["X-Cache"] == "BLOCKED"
        assert requests.post(c1+"/replica/reconcile",timeout=15).status_code == 200
        reply = info(front)
        assert reply.headers["X-Cache"] == "MISS" and reply.json()["quantity"] == 4
        assert info(front).headers["X-Cache"] == "HIT"


def test_delayed_begin_after_end_cannot_reopen(tmp_path):
    with stack(tmp_path) as (front,c1,c2,cp,servers,settings):
        token = "a"*32
        url = front+"/cache/invalidate/2/"
        assert requests.post(url+"end",json={"token":token},timeout=5).json()["state"] == "ended"
        servers[4].app = frontend_app(settings)
        assert requests.post(url+"begin",json={"token":token},timeout=5).json()["state"] == "ended"
        assert requests.get(front+"/cache/stats",timeout=5).json()["fenced_items"] == 0


def test_inflight_old_response_cannot_refill_after_write(tmp_path):
    with stack(tmp_path) as (front,c1,c2,cp,servers,settings):
        received, release = Event(), Event()
        original = requests.request
        def delay_old(method,url,*args,**kwargs):
            reply = original(method,url,*args,**kwargs)
            if url == c1+"/info/2" and not received.is_set():
                received.set()
                assert release.wait(10)
            return reply
        with patch("frontend.gateway.requests.request",side_effect=delay_old):
            with ThreadPoolExecutor(max_workers=1) as pool:
                pending = pool.submit(info,front)
                try:
                    assert received.wait(5)
                    assert update(c1,{"quantity_delta":-1}).status_code == 200
                    assert info(front).json()["quantity"] == 4
                finally:
                    release.set()
                # The overlapping read may return the old value, but cannot cache it.
                assert pending.result(timeout=10).json()["quantity"] == 5
        assert info(front).headers["X-Cache"] == "HIT"
        assert info(front).json()["quantity"] == 4
        assert requests.get(front+"/cache/stats",timeout=5).json()["discarded_fills"] == 1


def test_lost_begin_ack_and_catalog_restart_recover_without_write(tmp_path):
    with stack(tmp_path) as (front,c1,c2,cp,servers,settings):
        assert info(front).status_code == 200
        original = requests.post
        def lose_begin(url,*args,**kwargs):
            reply = original(url,*args,**kwargs)
            if url == front+"/cache/invalidate/2/begin":
                raise requests.Timeout("begin acknowledgement lost")
            return reply
        with patch("catalog.cache_fence.requests.post", side_effect=lose_begin):
            assert update(c1,{"quantity_delta":-1}).status_code == 503
        assert snapshot(cp)["books"][1]["quantity"] == 5
        assert requests.get(front+"/cache/stats",timeout=5).json()["fenced_items"] == 1
        servers[0].app = catalog_app(cp, True, CatalogSettings("primary", c2, 5, front))
        assert requests.post(c1+"/replica/reconcile",timeout=15).status_code == 200
        assert requests.get(front+"/cache/stats",timeout=5).json()["fenced_items"] == 0
        assert info(front).json()["quantity"] == 5


def test_failed_catalog_replication_keeps_fence_until_recovery(tmp_path):
    with stack(tmp_path) as (front,c1,c2,cp,servers,settings):
        assert info(front).status_code == 200
        original = requests.request
        def fail_snapshot(method,url,*args,**kwargs):
            if url == c2+"/replica/snapshot":
                raise requests.ConnectionError("secondary offline")
            return original(method,url,*args,**kwargs)
        with patch("catalog.replica.requests.request",side_effect=fail_snapshot):
            assert update(c1,{"quantity_delta":-1}).status_code == 503
            assert snapshot(cp)["books"][1]["quantity"] == 4
            assert requests.get(front+"/cache/stats",timeout=5).json()["fenced_items"] == 1
            reply = info(front)
            assert reply.status_code != 200 and reply.headers["X-Cache"] == "BLOCKED"
        assert requests.post(c1+"/replica/reconcile",timeout=15).status_code == 200
        assert info(front).json()["quantity"] == 4
        assert requests.get(front+"/cache/stats",timeout=5).json()["fenced_items"] == 0
