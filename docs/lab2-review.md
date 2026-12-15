# Lab 2 verification and code review

## Verified baseline

At commit `e83b07caf31448a32d45cd53fd5b5eb35330ca0f`, both CI workflows completed successfully on December 15, 2026:

- [Baseline and regression verification](https://github.com/Abdulrhman-Sawalmeh/bazar-online-bookstore/actions/runs/49574331865): **113 passed in 30.54s**, and 17 explicit Lab 1 Docker acceptance checks passed.
- [Lab 2 container verification](https://github.com/Abdulrhman-Sawalmeh/bazar-online-bookstore/actions/runs/49574332154): **78 explicit PASS checks**, final result `LAB 2 OVERALL RESULT: PASS`. All five services ran in Linux containers. Eight concurrent purchases for three remaining copies produced three successes and five stock conflicts. Both catalog replicas agreed on all seven books; both order replicas contained the same four completed orders. The verifier interrupted catalog replication, restarted the frontend with a durable active fence, verified absence of stale cache hits, restored the replica and confirmed persistence after container recreation.

The original job logs and uploaded artifacts are available from those runs. These results apply to the stated commit, not to subsequent code changes until their own runs complete.

## Review hardening

- Persist definitive catalog mutation rejections with their mutation ID. This prevents a lost out-of-stock rejection from turning into an unintended purchase after restocking.
- Treat malformed or undocumented HTTP 409 responses from catalog as uncertain writes, not as verified out-of-stock results.
- Reject malformed order snapshot status values rather than raising an unhandled type error.
- Validate frontend idempotency keys before constructing HTTP headers.
- Explicitly close SQLite connections in the frontend fence registry after transactions.
- Add targeted regression tests for lost rejection responses, malformed snapshots, ambiguous conflicts and invalid keys.

## Assignment cross-check

| Requirement in Lab2-v2 | Implementation / evidence |
| --- | --- |
| Seven books | Catalog seed and Docker checks |
| Two replicas per backend, one frontend | Five-container Compose stack |
| Load balancing | Thread-safe round-robin pools |
| Cache lookup results only, not writes | In-memory bounded LRU and explicit bypass |
| Server-push invalidation before writes | Durable begin/end write-fence protocol |
| Replica synchronization using REST | Fixed-primary versioned snapshots |
| Concurrent access and recovery | HTTP and container acceptance tests |
| Docker packaging (optional) | Implemented and verified |
| Query/buy latency with and without cache; consistency overhead; following cache miss | [Completed — 960 measured samples](performance/results.md) |
| Tables/plots and final submission documents/output | [Design](lab2-design.md), [output](lab2-output.txt), [results and plots](performance/results.md) |

The assignment does not specify categories for the three new books; the implementation assigns two to existing topics and one to a spring topic. Prices and quantities are sample values.

## Remaining limits

The system assumes one process per replica, a fixed primary and trusted service-network access. No automatic leader election or multi-frontend coherence is provided. It may reject operations during partitions rather than serve known stale data. Order and inventory databases are separate transactions; an unresolved pending order requires a retry using the same idempotency key. A lost primary or fence volume is not a supported recovery case. Cached results from a read overlapping a write may reflect the pre-write state but cannot refill the cache after invalidation. No unconditional exactly-once or distributed-transaction guarantee is claimed.

Final verification at commit `94d9c8dc4bce26c9109a1ae2173b7ae6f95181b3`: [125 pytest cases and 17 Lab 1 checks passed](https://github.com/Abdulrhman-Sawalmeh/bazar-online-bookstore/actions/runs/49605689140), and [78 Lab 2 container checks passed](https://github.com/Abdulrhman-Sawalmeh/bazar-online-bookstore/actions/runs/49605689304). The independent [benchmark workflow](https://github.com/Abdulrhman-Sawalmeh/bazar-online-bookstore/actions/runs/49605558148) passed all three configurations and produced 960 actual HTTP timing samples. See [performance results](performance/results.md), [final design](lab2-design.md), and [recorded runtime output](lab2-output.txt).
