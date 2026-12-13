"""Unit tests for cache policy and overlapping reads and writes."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import Mock

import pytest

from frontend.cache import ReadCache


def book(quantity=5, price=50):
    return {"title": "RPCs for Noobs", "quantity": quantity, "price": price}


def test_hit_and_miss():
    cache = ReadCache(2)
    loader = Mock(return_value=(book(), 200))
    assert cache.lookup(2, loader) == (book(), 200, "MISS")
    assert cache.lookup(2, loader) == (book(), 200, "HIT")
    assert loader.call_count == 1
    assert cache.stats()["hits"] == cache.stats()["misses"] == 1


def test_lru_eviction():
    cache = ReadCache(2)
    loader = Mock(return_value=(book(), 200))
    cache.lookup(1, loader)
    cache.lookup(2, loader)
    cache.lookup(1, loader)
    cache.lookup(3, loader)
    assert cache.lookup(1, loader)[2] == "HIT"
    assert cache.lookup(2, loader)[2] == "MISS"
    assert cache.stats()["size"] == 2
    assert cache.stats()["evictions"] == 2


def test_bypass_does_not_populate_or_replace():
    cache = ReadCache(2)
    assert cache.lookup(2, lambda: (book(4), 200), bypass=True)[2] == "BYPASS"
    assert cache.stats()["size"] == 0
    cache.lookup(2, lambda: (book(5), 200))
    assert cache.lookup(2, lambda: (book(4), 200), bypass=True)[0]["quantity"] == 4
    assert cache.lookup(2, lambda: (book(3), 200))[0]["quantity"] == 5
    assert cache.stats()["bypasses"] == 2


@pytest.mark.parametrize("body,status", [
    ({"reason": "not_found"}, 404), ({"reason": "replica_unavailable"}, 503),
    ({"title": "Book", "quantity": True, "price": 5}, 200),
    ({"title": "Book", "quantity": -1, "price": 5}, 200),
    ({"title": "Book", "quantity": 2, "price": -1}, 200),
    ({}, 200),
])
def test_errors_and_invalid_books_not_cached(body, status):
    cache = ReadCache(2)
    loader = Mock(return_value=(body, status))
    assert cache.lookup(2, loader)[2] == "MISS"
    assert cache.lookup(2, loader)[2] == "MISS"
    assert loader.call_count == 2
    assert cache.stats()["size"] == 0


def test_hit_returns_independent_copy():
    cache = ReadCache(2)
    cache.lookup(2, lambda: (book(), 200))
    result, _, _ = cache.lookup(2, lambda: (book(), 200))
    result["quantity"] = 0
    assert cache.lookup(2, lambda: (book(), 200))[0]["quantity"] == 5


def test_write_fences_require_matching_token():
    cache = ReadCache(2)
    cache.lookup(2, lambda: (book(), 200))
    cache.begin_write(2, "a")
    cache.begin_write(2, "a")
    cache.begin_write(2, "b")
    cache.end_write(2, "wrong")
    cache.end_write(2, "a")
    assert cache.lookup(2, lambda: (book(4), 200))[2] == "BLOCKED"
    cache.clear()
    assert cache.stats()["fenced_items"] == 1
    cache.end_write(2, "b")
    assert cache.lookup(2, lambda: (book(3), 200))[2] == "MISS"
    assert cache.lookup(2, lambda: (book(0), 200))[0]["quantity"] == 3
    assert cache.stats()["invalidations"] == 2


@pytest.mark.parametrize("operation", ["write", "clear"])
def test_inflight_read_cannot_refill_stale_data(operation):
    cache = ReadCache(2)
    started, release = Event(), Event()

    def old_load():
        started.set()
        assert release.wait(5)
        return book(5), 200

    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(cache.lookup, 2, old_load)
        try:
            assert started.wait(5)
            if operation == "write":
                cache.begin_write(2, "write-1")
                assert cache.lookup(2, lambda: (book(4), 200))[2] == "BLOCKED"
                cache.end_write(2, "write-1")
            else:
                cache.clear()
            assert cache.lookup(2, lambda: (book(4), 200))[2] == "MISS"
        finally:
            release.set()
        assert pending.result(timeout=5)[0]["quantity"] == 5
    assert cache.lookup(2, lambda: (book(0), 200)) == (book(4), 200, "HIT")
    assert cache.stats()["discarded_fills"] == 1
