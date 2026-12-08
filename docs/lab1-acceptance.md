# Lab 1 acceptance criteria

Source: Distributed and Operating Systems, Fall 2026, Lab1-v3, sections A–D and appendix.

## Architecture

Client -> Frontend (5000) -> Catalog (5001) or Order (5002).
Order -> Catalog (5001). Each service runs independently. Service addresses are configured through environment variables.

## Public interfaces

| Service | HTTP method and route | Expected behavior |
| --- | --- | --- |
| Frontend | GET /search/<topic> | Return matching IDs and titles |
| Frontend | GET /info/<id> | Return title, quantity and price |
| Frontend | POST /purchase/<id> | Delegate purchase to order service |
| Catalog | GET /search/<topic> | Query matching books |
| Catalog | GET /info/<id> | Query a single book |
| Catalog | POST /update/<id> | Change quantity by a signed delta and/or set price |
| Order | POST /purchase/<id> | Check availability, decrement stock and persist order |

PUT may also be supported for catalog updates. All responses, including errors, are JSON.

## Acceptance checks

- Exactly four initial books and two topics as specified in the assignment.
- Successful purchases reduce quantity by one and log the purchased title.
- Missing items return 404; insufficient stock returns 409; malformed input returns 400.
- Concurrent purchases cannot cause negative stock or overselling.
- Catalog and order data survive process and container restarts.
- Stock replenishment and price updates work independently.
- Three containers managed by Docker Compose, with host-side requests and service logs.
- Source comments, reproducible test output and a two-to-three-page design document under docs.
- Known limitations and running instructions documented honestly.

Lab 2 features (replication, load balancing and caching) will be considered only after Lab 1 verification.
