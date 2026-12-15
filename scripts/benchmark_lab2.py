"""Run controlled Lab 2 benchmarks in fresh five-container Compose projects.

Each configuration keeps replication enabled. The unfenced control has no
cache and no invalidation callbacks; it is not a normal deployment.
"""
import argparse
import csv
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
from time import perf_counter_ns
from uuid import uuid4

import requests

ROOT = Path(__file__).resolve().parents[1]
FRONT = "http://127.0.0.1:5100"
CAT = "http://127.0.0.1:5101"
ORDER = "http://127.0.0.1:5103"
MODES = ("cache_enabled", "cache_disabled", "unfenced_control")


def compose(project, mode, *args):
    files = ["-f", "docker-compose.lab2.yml"]
    if mode == "unfenced_control":
        files += ["-f", "docker-compose.benchmark-unfenced.yml"]
    return subprocess.run(
        ["docker", "compose", *files, "-p", project, *args], cwd=ROOT,
        env={**os.environ, "LAB2_CACHE_CAPACITY": "16" if mode == "cache_enabled" else "0"},
        check=True,
    )


class Trial:
    def __init__(self, mode, samples):
        self.mode, self.samples = mode, samples
        self.session = requests.Session()

    def request(self, method, url, *, label=None, expected_cache=None, **kwargs):
        start = perf_counter_ns()
        response = self.session.request(method, url, timeout=110, allow_redirects=False, **kwargs)
        elapsed = (perf_counter_ns() - start) / 1_000_000
        response.raise_for_status()
        assert response.status_code == 200, response.text
        cache = response.headers.get("X-Cache", "-")
        if expected_cache is not None:
            assert cache == expected_cache, (url, expected_cache, cache)
        body = response.json()
        if label:
            self.samples.append({"mode": self.mode, "operation": label,
                                 "latency_ms": round(elapsed, 6), "cache": cache})
        return body

    def lookup(self, item=2, label=None, cache=None):
        return self.request("GET", f"{FRONT}/info/{item}", label=label, expected_cache=cache)

    def update(self, item=2, label=None, **payload):
        return self.request("POST", f"{CAT}/update/{item}", label=label, json=payload,
                            headers={"X-Mutation-ID": "bench-" + uuid4().hex})

    def buy(self, label=None):
        return self.request("POST", FRONT + "/purchase/2", label=label,
                            headers={"Idempotency-Key": "bench-" + uuid4().hex})

    def run(self, reads, writes):
        for url in (CAT, ORDER):
            self.request("POST", url + "/replica/reconcile")
        enabled = self.mode == "cache_enabled"
        warm = "HIT" if enabled else "DISABLED"
        cold = "MISS" if enabled else "DISABLED"

        # Equal initial stock and order-history length in all configurations.
        self.update(quantity_delta=writes + 20)
        for _ in range(5):
            self.lookup()
        for _ in range(reads):
            self.lookup(label="lookup", cache=warm)
        for _ in range(4):
            self.request("GET", FRONT + "/search/distributed%20systems")
        for _ in range(reads):
            self.request("GET", FRONT + "/search/distributed%20systems", label="search")

        # Warm up the order path and verify the cache transition.
        for _ in range(4):
            self.lookup()
            self.buy()
            self.lookup(cache=cold)
        for _ in range(writes):
            before = self.lookup(cache=warm)
            order = self.buy(label="purchase")
            after = self.lookup(label="post_purchase_lookup", cache=cold)
            assert order["status"] == "success"
            assert after["quantity"] == before["quantity"] - 1
            assert self.lookup(cache=warm) == after

        for i in range(writes):
            before = self.lookup(cache=warm)
            price = 75 + i % 2
            self.update(label="catalog_update", quantity_delta=1, price=price)
            after = self.lookup(label="post_update_lookup", cache=cold)
            assert after["quantity"] == before["quantity"] + 1
            assert after["price"] == price
            assert self.lookup(cache=warm) == after
        # Explicitly compare both replicas after the timed work.
        for item in range(1, 8):
            a = self.request("GET", CAT + f"/info/{item}")
            b = self.request("GET", f"http://127.0.0.1:5102/info/{item}")
            assert a == b
        a = self.request("GET", ORDER + "/orders")
        b = self.request("GET", "http://127.0.0.1:5104/orders")
        assert a == b and len(a) == writes + 4
        print("CONSISTENCY PASS:", self.mode, flush=True)


def summarize(samples):
    rows = []
    for mode in MODES:
        operations = sorted({r["operation"] for r in samples if r["mode"] == mode})
        for operation in operations:
            values = sorted(r["latency_ms"] for r in samples
                            if r["mode"] == mode and r["operation"] == operation)
            p95 = values[max(0, (95 * len(values) + 99) // 100 - 1)]
            rows.append(dict(mode=mode, operation=operation, n=len(values),
                             mean_ms=round(statistics.mean(values), 6),
                             median_ms=round(statistics.median(values), 6),
                             p95_ms=round(p95, 6)))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reads", type=int, default=80)
    parser.add_argument("--writes", type=int, default=40)
    parser.add_argument("--output", type=Path, default=ROOT / "docs" / "performance")
    args = parser.parse_args()
    if args.reads < 2 or args.writes < 2:
        parser.error("Use at least two samples per operation")
    samples = []
    metadata = dict(platform=platform.platform(), python=platform.python_version(),
                    cpu_count=os.cpu_count(), reads=args.reads, writes=args.writes,
                    commit=os.getenv("GITHUB_SHA") or subprocess.check_output(
                        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                    run_id=os.getenv("GITHUB_RUN_ID", "local"))
    print("BENCHMARK_METADATA " + json.dumps(metadata), flush=True)
    for mode in MODES:
        project = "bazar-bench-" + uuid4().hex[:10]
        print("MODE:", mode, project, flush=True)
        try:
            compose(project, mode, "up", "--build", "-d", "--wait", "--wait-timeout", "120")
            trial = Trial(mode, samples)
            try:
                trial.run(args.reads, args.writes)
            finally:
                trial.session.close()
        finally:
            compose(project, mode, "down", "-v", "--remove-orphans")
    args.output.mkdir(parents=True, exist_ok=True)
    rows = summarize(samples)
    for filename, data in (("raw.csv", samples), ("summary.csv", rows)):
        with (args.output / filename).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(data[0]))
            writer.writeheader()
            writer.writerows(data)
    (args.output / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    # Emit exact machine-readable data for archival from CI logs as well.
    for row in samples:
        print("BENCHMARK_SAMPLE " + json.dumps(row, separators=(",", ":")))
    print("BENCHMARK_SUMMARY " + json.dumps(rows, separators=(",", ":")))
    print("BENCHMARK OVERALL RESULT: PASS", flush=True)


if __name__ == "__main__":
    main()
