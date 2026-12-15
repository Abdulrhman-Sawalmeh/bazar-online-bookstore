"""Host-driven acceptance test of the five-container Lab 2 deployment.

Requires Docker Compose v2 and requests. Uses a unique project and fresh
volumes; ports 5100-5104 must be free. Never removes a normal deployment.
"""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4

import requests


ROOT = Path(__file__).resolve().parents[1]
SERVICES = {name: f"http://127.0.0.1:{port}" for name, port in (
    ("frontend", 5100), ("catalog1", 5101), ("catalog2", 5102),
    ("order1", 5103), ("order2", 5104),
)}


def compose(project, *args):
    return subprocess.run(
        ["docker", "compose", "-f", "docker-compose.lab2.yml", "-p", project, *args],
        cwd=ROOT, env={**os.environ, "LAB2_CACHE_CAPACITY": "16"}, check=True,
    )


def call(service, method, path, expected=200, **kwargs):
    response = requests.request(method, SERVICES[service] + path, timeout=110, **kwargs)
    body = response.json()
    print(f"{method} {service}{path} -> {response.status_code} cache={response.headers.get('X-Cache', '-')}", flush=True)
    print(json.dumps(body, ensure_ascii=False, sort_keys=True), flush=True)
    allowed = (expected,) if isinstance(expected, int) else expected
    if response.status_code not in allowed:
        raise AssertionError(f"Expected {allowed}, got {response.status_code}: {body}")
    return response


def require(condition, label):
    if not condition:
        raise AssertionError(label)
    print(f"PASS: {label}", flush=True)


def reconcile():
    for primary in ("catalog1", "order1"):
        call(primary, "POST", "/replica/reconcile")


def info(item, disposition=None, quantity=None, price=None):
    response = call("frontend", "GET", f"/info/{item}")
    if disposition is not None:
        require(response.headers.get("X-Cache") == disposition, f"book {item} cache {disposition}")
    body = response.json()
    if quantity is not None:
        require(body["quantity"] == quantity, f"book {item} quantity {quantity}")
    if price is not None:
        require(body["price"] == price, f"book {item} price {price}")
    return body


def purchase(item, key, expected=200, service="frontend"):
    return call(service, "POST", f"/purchase/{item}", expected,
                headers={"Idempotency-Key": key}).json()


def check_catalogs():
    for item in range(1, 8):
        a = call("catalog1", "GET", f"/info/{item}").json()
        b = call("catalog2", "GET", f"/info/{item}").json()
        require(a == b, f"catalog replicas agree for book {item}")


def check_orders(count):
    a = call("order1", "GET", "/orders").json()
    b = call("order2", "GET", "/orders").json()
    require(a == b and len(a) == count, f"both replicas contain {count} completed orders")
    return a


def main():
    project = "bazar-lab2-verify-" + uuid4().hex[:10]
    print(f"Verification project: {project}", flush=True)
    try:
        compose(project, "config", "--quiet")
        compose(project, "up", "--build", "-d", "--wait", "--wait-timeout", "120")
        compose(project, "ps")
        for service in SERVICES:
            require(call(service, "GET", "/health").json()["status"] == "ok", service + " healthy")
        reconcile()

        ids = []
        for topic in ("distributed%20systems", "undergraduate%20school", "spring"):
            ids.extend(row["id"] for row in call("frontend", "GET", "/search/" + topic).json())
        require(sorted(ids) == list(range(1, 8)), "seven books across three topics")
        check_catalogs()

        info(2, "MISS", 5, 50)
        info(2, "HIT", 5, 50)
        response = call("frontend", "GET", "/info/2?cache=off")
        require(response.headers.get("X-Cache") == "BYPASS", "uncached lookup bypass")
        first = purchase(2, "docker-purchase-1")
        require(first["message"] == "bought book RPCs for Noobs", "successful purchase")
        info(2, "MISS", 4, 50)
        info(2, "HIT", 4, 50)
        require(purchase(2, "docker-purchase-1") == first, "same key through other order replica")
        # An idempotent replay must not decrement stock, regardless of its cache disposition.
        info(2, quantity=4)
        purchase(3, "docker-purchase-1", 409)
        check_orders(1)

        call("catalog2", "PUT", "/update/2", json={"quantity_delta": 2, "price": 75})
        info(2, "MISS", 6, 75)
        info(2, "HIT", 6, 75)
        call("frontend", "GET", "/info/99", 404)
        purchase(99, "missing-book", 404)

        def concurrent_buy(index):
            response = requests.post(SERVICES["frontend"] + "/purchase/4",
                                     headers={"Idempotency-Key": f"concurrent-{index}"}, timeout=110)
            return response.status_code, response.json()

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(concurrent_buy, range(8)))
        print(json.dumps(results, ensure_ascii=False), flush=True)
        require(sorted(status for status, _ in results) == [200] * 3 + [409] * 5,
                "eight concurrent purchases: three successful, five out of stock")
        info(4, quantity=0)
        check_catalogs()
        check_orders(4)

        # Interrupt replication after warming a cache entry. No stale hit is allowed.
        info(2, quantity=6)
        compose(project, "stop", "catalog2")
        headers = {"X-Mutation-ID": "docker-recovery-update"}
        call("catalog1", "POST", "/update/2", 503, headers=headers, json={"quantity_delta": -1})
        stats = call("frontend", "GET", "/cache/stats").json()
        require(stats["fenced_items"] == 1, "failed sync retains write fence")
        # Recreate frontend using the same fence volume.
        compose(project, "restart", "frontend")
        compose(project, "up", "-d", "--no-deps", "--wait", "--wait-timeout", "60", "frontend")
        require(call("frontend", "GET", "/cache/stats").json()["fenced_items"] == 1,
                "frontend restart restores fence")
        response = call("frontend", "GET", "/info/2", (502, 503))
        require(response.headers.get("X-Cache") != "HIT", "no stale hit during outage")

        compose(project, "up", "-d", "--no-deps", "--wait", "--wait-timeout", "60", "catalog2")
        reconcile()
        call("catalog1", "POST", "/update/2", headers=headers, json={"quantity_delta": -1})
        info(2, "MISS", 5, 75)
        info(2, "HIT", 5, 75)
        require(call("frontend", "GET", "/cache/stats").json()["fenced_items"] == 0,
                "recovery releases fence")
        check_catalogs()
        orders = check_orders(4)

        compose(project, "down")
        compose(project, "up", "-d", "--wait", "--wait-timeout", "120")
        reconcile()
        info(2, "MISS", 5, 75)
        info(4, quantity=0)
        check_catalogs()
        require(check_orders(4) == orders, "order history persists across container recreation")
        print("LAB 2 OVERALL RESULT: PASS", flush=True)
    finally:
        try:
            compose(project, "logs", "--no-color")
        finally:
            compose(project, "down", "-v", "--remove-orphans")


if __name__ == "__main__":
    main()
