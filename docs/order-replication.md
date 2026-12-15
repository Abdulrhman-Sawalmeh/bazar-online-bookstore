# Order replication

The replicated order deployment uses a fixed primary and one secondary, each with its own SQLite file. Set ORDER_ROLE, ORDER_PEER_URL and CATALOG_URL for each process. Standalone mode remains the Lab 1 default. Each replica runs one threaded process. Use fresh dedicated replicated volumes.

## Purchase protocol

1. The frontend distributes purchase requests across the two order endpoints. A client may send an Idempotency-Key (1–100 letters, digits, dots, underscores or hyphens). The frontend generates a key in multi-order mode if none is supplied.
2. The secondary forwards the purchase and its key to the primary. The primary serializes requests, synchronizes pending replication, and checks for an existing order using the same key.
3. A new order intent is persisted and synchronously replicated before contacting the catalog. The stock decrement uses X-Mutation-ID = order:<key>. The catalog records a successful mutation atomically with its inventory change. It also persists definitive rejected mutations under the same ID, so a lost out-of-stock response cannot turn into a purchase after restocking.
4. On catalog success, the primary completes the order with the returned price and synchronizes its versioned snapshot before confirming success. Rejected orders are recorded but excluded from GET /orders.
5. If a reply is lost or a write is uncertain, retry the same item with the original key. A completed order is returned without another decrement. An unfinished intent retries the same catalog mutation ID. A different item with an existing key is rejected.

GET /orders on the secondary validates its local snapshot version and digest against the primary. A stale or unreachable replica returns an error instead of known stale data. POST /replica/reconcile on the primary resends its current order snapshot; it does not initiate new purchases or automatically execute pending intents.

## Limits

This is a fixed-primary protocol, not consensus or automatic failover. It prioritizes consistency over availability. Both primary databases must retain their durable data. Snapshots grow with order history; incremental replication and compaction would be preferable at scale. Internal REST endpoints are for a trusted service network.

The catalog and order are still separate transactions. A crash may temporarily leave reduced stock and a pending order, until a client retries with the same key. If an uncertain attempt never reached a durable catalog decision, a later retry can attempt a purchase against then-current stock. If a definitive rejection was recorded, retrying the same mutation ID preserves that rejection. A new key always represents a new attempt. Clients should generate their own key before sending a purchase so they can recover even when no response is received. Catalog mutation IDs are reserved for their intended operation; do not reuse order-prefixed IDs in manual updates.

No cache consistency guarantee is claimed until the next stages integrate write fencing and invalidation.
