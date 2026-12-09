"""Verify Lab 1 via real HTTP calls against an isolated, fresh Compose project.

Run from repository root with: python scripts/verify.py
Requires Docker Compose and the Python dependencies. The verification project
has its own volumes; it never deletes the normal deployment's data.
"""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

import requests


ROOT = Path(__file__).resolve().parents[1]
FRONTEND = "http://127.0.0.1:5000"
CATALOG = "http://127.0.0.1:5001"
ORDER = "http://127.0.0.1:5002"


def compose(project, *args):
    return subprocess.run(
        ["docker", "compose", "-p", project, *args],
        cwd=ROOT, check=True, text=True,
    )


def request(method, base, path, status=200, **kwargs):
    response = requests.request(method, base + path, timeout=60, **kwargs)
    body = response.json()
    if response.status_code != status:
        raise AssertionError(f"{method} {path}: expected {status}, got {response.status_code}: {body}")
    print(f"{method} {base}{path} -> {response.status_code}", flush=True)
    print(json.dumps(body, indent=2, ensure_ascii=False), flush=True)
    return body


def require(condition, label):
    if not condition:
        raise AssertionError(label)
    print(f"PASS: {label}", flush=True)


def main():
    project = "bazar-verify-" + uuid4().hex[:10]
    print(f"Verification project: {project}", flush=True)
    try:
        compose(project, "config", "--quiet")
        compose(project, "up", "--build", "-d", "--wait", "--wait-timeout", "120")
        compose(project, "ps")
        for base, service in [(FRONTEND, "frontend"), (CATALOG, "catalog"), (ORDER, "order")]:
            require(request("GET", base, "/health")["service"] == service, service + " healthy")

        first = request("GET", FRONTEND, "/search/distributed%20systems")
        second = request("GET", FRONTEND, "/search/undergraduate%20school")
        require([book["id"] for book in first + second] == [1, 2, 3, 4], "four required books")
        require(request("GET", FRONTEND, "/search/unknown") == [], "unknown topic")
        initial = request("GET", FRONTEND, "/info/2")
        require(initial == {"title": "RPCs for Noobs", "quantity": 5, "price": 50}, "initial book details")
        purchased = request("POST", FRONTEND, "/purchase/2")
        require(purchased["message"] == "bought book RPCs for Noobs", "successful purchase")
        require(request("GET", FRONTEND, "/info/2")["quantity"] == 4, "stock decrement")
        request("GET", FRONTEND, "/info/99", 404)
        request("POST", FRONTEND, "/purchase/99", 404)
        request("POST", CATALOG, "/update/2", 400, json={"price": -1})
        request("PUT", CATALOG, "/update/2", json={"quantity_delta": 2, "price": 60})
        require(request("GET", FRONTEND, "/info/2")["quantity"] == 6, "restock")
        require(request("GET", FRONTEND, "/info/2")["price"] == 60, "price update")

        def buy(_):
            response = requests.post(FRONTEND + "/purchase/4", timeout=60)
            return response.status_code, response.json()

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(buy, range(8)))
        print(json.dumps(results, indent=2), flush=True)
        require(sorted(status for status, _ in results) == [200] * 3 + [409] * 5, "eight concurrent buys, three successes")
        require(request("GET", FRONTEND, "/info/4")["quantity"] == 0, "no overselling")
        orders = request("GET", ORDER, "/orders")
        require(len(orders) == 4, "four completed purchases")

        # Remove containers, not volumes, then recreate the deployment.
        compose(project, "down")
        compose(project, "up", "-d", "--wait", "--wait-timeout", "120")
        require(request("GET", FRONTEND, "/info/2")["quantity"] == 6, "catalog persists")
        require(request("GET", FRONTEND, "/info/2")["price"] == 60, "price persists")
        require(request("GET", ORDER, "/orders") == orders, "order history persists")
        require(request("GET", FRONTEND, "/info/4")["quantity"] == 0, "depleted stock persists")
        print("OVERALL RESULT: PASS", flush=True)
    finally:
        # Always collect logs and clean up only the uniquely named test project.
        try:
            compose(project, "logs", "--no-color")
        finally:
            compose(project, "down", "-v", "--remove-orphans")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"OVERALL RESULT: FAIL: {error}", file=sys.stderr)
        raise
