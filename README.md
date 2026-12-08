# Bazar.com Online Bookstore

A small distributed bookstore for Distributed and Operating Systems, Fall 2026.

## Lab 1 scope

Implement three independent Python/Flask services communicating via HTTP REST and JSON:

- Frontend: search, book information and purchase requests.
- Catalog: four required books, inventory, prices and updates.
- Order: purchase validation and persistent order history.

Each backend owns its own SQLite database. The services will run in three Linux containers managed by Docker Compose. Lab 2 replication and caching are intentionally out of scope for this milestone.

Development and verification are tracked incrementally in Git. See the design and acceptance criteria under `docs/` as they are added.
