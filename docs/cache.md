# Frontend cache and coordinated invalidation

The frontend retains successful book-detail lookups in a bounded in-memory LRU cache keyed by book ID. Entries contain title, quantity and price. Searches, purchases, errors and malformed responses are not cached. Misses use the round-robin catalog pool. Deploy exactly one threaded frontend process and one fixed primary process for each backend pair.

## Configuration and measurement

- FRONTEND_CACHE_CAPACITY defaults to 0 (disabled). Set it to a positive integer for caching.
- FRONTEND_FENCE_DB must point to a durable SQLite file when caching is enabled. The file contains only fence metadata, never cached book values. Keep it on a persistent volume across frontend restarts.
- Set CATALOG_FRONTEND_URL on the primary catalog to the frontend HTTP address. All inventory changes, including purchases and updates forwarded by the secondary, must pass through this primary.
- For a baseline with cache disabled, keep the fence registry and callback configuration enabled if measuring only the difference in lookup caching.

GET /info/<id> reports X-Cache: HIT, MISS, BYPASS, BLOCKED or DISABLED. GET /info/<id>?cache=off or X-Cache-Bypass: 1 performs an uncached lookup without filling or changing the cache. GET /cache/stats exposes counters; POST /cache/clear clears entries without releasing active write fences.

## Synchronous invalidation protocol

1. Under the primary catalog lock, synchronize any unfinished replica version and release a previously journaled fence.
2. Persist a fresh token and item ID in the primary catalog's cache_fence_journal before sending POST /cache/invalidate/<id>/begin to the frontend.
3. The frontend persists an active fence and evicts the entry before acknowledging begin. An invalid or unavailable acknowledgement prevents the inventory mutation. Duplicate begin calls are idempotent. An already-ended token cannot be reopened.
4. The primary commits its validated inventory mutation and synchronizes the secondary catalog snapshot. During this process, fenced lookups bypass the cache and do not refill it.
5. Only after successful synchronization, send POST /cache/invalidate/<id>/end. The frontend durably closes the matching fence and removes any affected entry. The primary deletes its journal record after the acknowledgement.
6. If any step fails, subsequent primary operations or explicit POST /replica/reconcile synchronize the durable state before closing the journaled fence. The next lookup fetches the current data.

A generation counter discards fills that overlap a write or clear. The cache mutex is not held during backend HTTP calls. An overlapping read may return a value obtained before the write, but cannot insert that value into the cache after invalidation. A lookup starting after a successful mutation cannot use its old cached value under the stated deployment assumptions.

## Limits and recovery

This is a trusted local service-network protocol, not a public administration API. Do not expose internal replication or invalidation routes to untrusted callers. Do not enable a cache with an unfenced catalog writer. Do not switch cache configuration while the deployment is active. Keep both the frontend fence database and primary catalog database intact during recovery. Restarting a frontend restores active tokens before serving requests; cache values themselves are lost. Restarting the catalog retains the pending journal. A delayed begin after an end is ignored using persistent tombstones. Tombstones accumulate; safe compaction is outside this coursework.

Failures may reduce availability: if an acknowledgement or replica synchronization is unavailable, a fenced lookup can return an error, and the primary may reject writes. A committed mutation may still report an uncertain outcome; retry purchases using the same Idempotency-Key. No automatic leader election, multi-frontend coherence, or recovery from lost durable volumes is claimed. The five-container Compose deployment is the next stage. See tests/test_cache_invalidation.py for real HTTP tests of purchase, direct updates, interrupted callbacks and replication, restarts, and stale-fill races.
