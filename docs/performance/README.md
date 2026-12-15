# Lab 2 benchmark methodology

The assignment requires measured average query and purchase response times, comparison with and without caching, consistency overhead, and latency of the first miss after invalidation. See Lab2-v2, Experimental Evaluation and Measurements.

## Reproduction

From the repository root, with Python 3.12, Docker Compose v2 and ports 5100–5104 free:

```sh
python -m pip install -r requirements.txt
python scripts/benchmark_lab2.py
python scripts/render_benchmark.py
```

Stop any normal Lab 2 deployment before the experiments. Each trial creates an isolated five-container Compose project with fresh volumes and deletes only its own resources after completing.

The default workload has 80 timed repeated book lookups, 80 timed topic searches, 40 timed purchases, 40 timed direct catalog updates, 40 timed first lookups after purchase and 40 timed first lookups after direct update, per configuration (320 samples per configuration; 960 total). Warm-up requests and correctness checks are excluded from the timing samples. All timed requests are sequential; this is not a throughput benchmark.

| Mode | Book lookup cache | Invalidation callbacks | Replication |
| --- | --- | --- | --- |
| cache_enabled | LRU, capacity 16 | On | On |
| cache_disabled | Off | On | On |
| unfenced_control | Off | Off | On |

The last mode is a controlled experiment only: the cache must remain disabled whenever invalidation callbacks are disabled. The normal deployment is unchanged.

Measurements use a monotonic high-resolution clock around each client-observed HTTP request. The benchmark verifies expected cache headers, the exact inventory change and price after writes, and matching replica data at the end of each trial. All three modes use equal starting inventories and equal numbers of purchases and updates. Mean, median and nearest-rank P95 are calculated from measured samples. Estimated invalidation overhead is the difference between mean direct update latency in the two cache-disabled modes. This estimate also includes fence journal and persistence work and is subject to run-to-run noise.

## Generated results

The scripts generate raw.csv, summary.csv, metadata.json, results.md, reads.svg and writes.svg in docs/performance. The performance workflow also uploads these files and the complete benchmark console output as an artifact. No numerical results are supplied in this methodology file.

[Performance experiment run](https://github.com/Abdulrhman-Sawalmeh/bazar-online-bookstore/actions/runs/49605558148)

## Verified pre-benchmark implementation

At commit 3ea404d6a935ac0d9c9836aec4251583ee3bbe3e, 125 automated tests passed in 32.95 seconds, plus 17 explicit Lab 1 Docker checks and 78 explicit Lab 2 Docker checks. These are functional verification counts, not performance measurements.

- [Regression workflow](https://github.com/Abdulrhman-Sawalmeh/bazar-online-bookstore/actions/runs/49584956007)
- [Five-container verification](https://github.com/Abdulrhman-Sawalmeh/bazar-online-bookstore/actions/runs/49584956027)
