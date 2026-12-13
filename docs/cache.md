# Frontend cache — foundation

The frontend can retain successful book detail lookups in a bounded in-memory LRU (least recently used) cache keyed by book ID. Entries contain title, quantity and price. Searches, purchases, errors and malformed responses are not cached. Misses use the existing round-robin catalog pool. The cache is not shared between frontend processes, so the final Lab 2 deployment uses a single frontend process.

## Configuration and measurement

FRONTEND_CACHE_CAPACITY defaults to 0 (disabled). A positive value enables the cache implementation for controlled testing. **Do not enable it in a live mutable deployment until the next stage wires all catalog writes into the invalidation protocol.**

- GET /info/<id> reports X-Cache: HIT, MISS, BYPASS, BLOCKED or DISABLED.
- GET /info/<id>?cache=off or X-Cache-Bypass: 1 performs an uncached lookup without filling or changing the cache.
- GET /cache/stats exposes hits, misses, bypasses, blocked lookups, invalidations, evictions, discarded fills, size and capacity.
- POST /cache/clear drops entries and prevents outstanding reads from filling the cleared generation.

The cache mutex is never held across network requests. The begin_write/end_write methods evict the item and prevent cache fills while a matching write fence is active. A generation counter invalidates in-flight fills that began before a write or clear. Reads already overlapping a mutation can return their original backend result, but cannot reintroduce that result into the cache. Multiple write tokens are tracked independently.

## Next stage

These primitives are tested locally within the cache implementation. The primary catalog must invoke frontend invalidation before mutating inventory and release its fence only when safe. Lost acknowledgements, delayed callbacks and process restarts must be considered in the cross-service protocol. No end-to-end strong consistency claim is made yet. Direct catalog updates and purchases are not connected to cache invalidation in this stage. Use the default disabled setting until the integration is verified.
