# Lab 2 — implementation and acceptance plan

**Implementation status:** Completed. See [final design](lab2-design.md), [runtime output](lab2-output.txt), [performance results](performance/results.md) and [verification review](lab2-review.md). The sequence below records the original development plan.

Source: Lab2-v2, Distributed Operating Systems, Fall 2026.

The branch lab1-final preserves the verified three-service Lab 1 submission. This branch extends it incrementally.

## Requirements

- Seven books: preserve the original four and add the three specified titles.
- One frontend, two catalog replicas and two order replicas, each backend with its own persistent SQLite file.
- Round-robin routing to backend replicas; a single frontend with an in-memory read cache.
- Writes bypass the cache. Backend replicas request cache invalidation before database writes.
- Coordinate replica writes and prevent stale cache fills during concurrent reads and writes.
- Use REST for all inter-service communication.
- Docker Compose deployment (optional in the assignment, included here).
- Measure query and purchase latency, compare cached and uncached reads, measure invalidation overhead and the following cache miss. Publish raw data, tables and plots generated from real experiments.
- Include source documentation, run output, design tradeoffs, known limitations and reproducible instructions in docs.

## Development sequence

1. Add the Lab 2 catalog seed and configurable round-robin routing without breaking the single-service Lab 1 configuration.
2. Implement coordinated catalog writes and ordered, idempotent replica synchronization. A primary handles catalog mutations. Do not serve a replica that is known to be out of sync.
3. Replicate order records with stable identifiers, handle ambiguous writes and provide a reconciliation strategy.
4. Implement the frontend read cache and server-push invalidation. Protect against in-flight stale fills using write fencing/versioning; test concurrent reads and updates. Do not cache purchases or updates.
5. Deploy five containers with independent volumes; verify synchronization and failure handling using real HTTP calls.
6. Run repeatable performance experiments, generate plots and complete Lab 2 documentation.

During incremental development, multiple backend URLs were a routing foundation until synchronization and cache consistency were wired. The completed stack preserves the existing Lab 1 Compose deployment and tests. Availability may be sacrificed during failures; do not claim distributed atomicity or strong consistency without tests that establish the stated guarantees.
