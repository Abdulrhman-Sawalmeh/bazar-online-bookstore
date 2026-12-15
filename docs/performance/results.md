# Lab 2 performance results

Measured commit: `25bd0dd0314b8b491b0c99eea500d200eaef7ef8`.
Run ID: 49605558148. Platform: Linux-7.0.0-1018-aws-x86_64-with-glibc2.43; Python 3.12.16; logical CPUs: 4.

Three fresh five-container deployments on the same host. Each uses the same sequential workload and warm-up, persistent SQLite storage and replication. Times are client-observed HTTP round trips in milliseconds, not server CPU times.

| Configuration | Lookup cache | Invalidation callbacks |
| --- | --- | --- |
| Cache enabled | LRU, capacity 16 | Enabled |
| Cache disabled | Off | Enabled |
| Unfenced control | Off | Disabled (experiment only) |

| Operation | Configuration | N | Mean (ms) | Median (ms) | P95 (ms) |
| --- | --- | ---: | ---: | ---: | ---: |
| Warm lookup | Cache enabled | 80 | 1.233 | 1.230 | 1.308 |
| Warm lookup | Cache disabled | 80 | 4.526 | 4.804 | 6.817 |
| Warm lookup | Unfenced control | 80 | 4.097 | 4.685 | 5.209 |
| Topic search | Cache enabled | 80 | 4.947 | 4.891 | 6.872 |
| Topic search | Cache disabled | 80 | 4.424 | 4.851 | 6.688 |
| Topic search | Unfenced control | 80 | 4.140 | 4.571 | 5.148 |
| Purchase | Cache enabled | 40 | 29.100 | 28.283 | 37.009 |
| Purchase | Cache disabled | 40 | 28.548 | 28.632 | 31.120 |
| Purchase | Unfenced control | 40 | 22.709 | 21.926 | 29.535 |
| Catalog update | Cache enabled | 40 | 12.076 | 12.018 | 12.425 |
| Catalog update | Cache disabled | 40 | 12.440 | 12.238 | 14.599 |
| Catalog update | Unfenced control | 40 | 5.964 | 5.931 | 6.447 |
| First lookup after purchase | Cache enabled | 40 | 4.295 | 4.693 | 5.145 |
| First lookup after purchase | Cache disabled | 40 | 4.182 | 4.321 | 5.266 |
| First lookup after purchase | Unfenced control | 40 | 4.116 | 4.499 | 4.933 |
| First lookup after update | Cache enabled | 40 | 4.240 | 4.464 | 5.408 |
| First lookup after update | Cache disabled | 40 | 4.257 | 4.729 | 5.531 |
| First lookup after update | Unfenced control | 40 | 4.087 | 4.305 | 5.459 |

## Interpretation

- Warm lookup: 1.233 ms with caching versus 4.526 ms without caching; 72.8% lower mean latency (negative indicates slower), ratio 3.67x.
- Purchase: 29.100 ms with cache versus 28.548 ms without. Purchases always bypass the cache and still perform replicated writes.
- Estimated consistency overhead: +6.477 ms per direct catalog update, comparing cache-disabled deployments with and without invalidation callbacks. This difference includes callback and fence-journal work plus run-to-run noise; it is not a direct isolated callback measurement.
- First lookup after purchase: 4.295 ms. First lookup after direct update: 4.240 ms. Both are verified cache misses.
- Topic search is not cached; variation reflects transport and measurement noise.
- All trials assert correct stock and prices after each write, correct cache disposition, and equality of both catalog and order replicas.

## Figures

![Read latency](reads.svg)

![Write latency](writes.svg)

## Limits and reproduction

Single-host Docker, sequential requests, seven books and one run per mode in fixed order; these results do not establish throughput, scalability or statistical significance. Host scheduling, startup order and disk I/O affect measurements. P95 uses the nearest-rank method. The warm hit workload deliberately measures best-case repeated lookups, not a general workload hit ratio.

Reproduce from the repository root with ports 5100–5104 free: `python scripts/benchmark_lab2.py` then `python scripts/render_benchmark.py`. Each trial creates and deletes only its temporary Compose project. The unfenced override must never be used with a live cache.

Raw samples: [raw.csv](raw.csv). Summary: [summary.csv](summary.csv). Environment: [metadata.json](metadata.json).
