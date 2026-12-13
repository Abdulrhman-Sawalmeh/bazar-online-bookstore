# Catalog replication

Two catalog processes each own a SQLite database. Set CATALOG_ROLE to primary or secondary, CATALOG_PEER_URL to the other catalog's HTTP address, and CATALOG_LAB2=true on both. Use one threaded process per role; do not run multiple primary workers. The default standalone mode preserves the Lab 1 behavior.

## Protocol

- The primary serializes mutations using a process lock. A mutation transaction stores the new stock/price, increments a durable version, and optionally records the result under X-Mutation-ID.
- The primary sends an absolute, versioned snapshot of all books to the secondary. The secondary validates the payload and digest, applies it transactionally, and acknowledges the exact version and digest.
- A successful update is returned only after the acknowledgement is stored. A secondary forwards all writes to the primary. Repeating a successful mutation with the same ID and payload does not decrement again.
- Before a primary read or further mutation, an unacknowledged version must be synchronized. A secondary reads a local SQLite snapshot and validates its version and digest against the primary before returning it. If validation fails, return 503 rather than stale data.
- POST /replica/reconcile on the primary explicitly resends the current snapshot. GET /replica/state reports validated primary state. POST /replica/snapshot is the internal secondary endpoint.

The primary is the authority. Use distinct fresh volumes for the replica pair. No leader election or automatic failover is included. Internal replication endpoints assume trusted service-network access; they are not suitable for public exposure. The protocol favors consistency over availability during a partition. Loss of the primary's durable database is not a supported recovery case. A secondary that has conflicting data at the same version after initial synchronization requires operator investigation rather than silent overwrite.

Full snapshots are appropriate for seven books but not for a large catalog. Version validation adds an HTTP round trip to secondary reads. The future frontend cache must coordinate invalidation with this write protocol; caching is not enabled in this stage. Order replication and end-to-end purchase reconciliation are also still pending.

Tests cover concurrent inventory decrements, writes through either replica, idempotent retries, rejection of older snapshots, failed replication, and recovery.
