# Bazar.com — Online Bookstore

Distributed and Operating Systems — Fall 2026

## Lab 2 — Replication, caching and consistency

Lab 2 extends Lab 1 with seven books, two catalog replicas, two order replicas, round-robin routing, a single frontend LRU cache and synchronous server-push invalidation. The original Lab 1 submission is preserved on [lab1-final](https://github.com/Abdulrhman-Sawalmeh/bazar-online-bookstore/tree/lab1-final).

### Run Lab 2

From the repository root with Docker Compose v2:

```sh
docker compose -f docker-compose.lab2.yml -p bazar-lab2 up --build -d --wait
docker compose -f docker-compose.lab2.yml -p bazar-lab2 ps
curl -X POST http://localhost:5101/replica/reconcile
curl -X POST http://localhost:5103/replica/reconcile
curl -i http://localhost:5100/info/2
curl -i http://localhost:5100/info/2
curl -X POST -H "Idempotency-Key: demo-1" http://localhost:5100/purchase/2
curl -i http://localhost:5100/info/2
```

Use curl.exe in Windows PowerShell. See [full deployment guide](docs/lab2-deployment.md). Host ports 5100–5104 are separate from Lab 1.

### Lab 2 submission

- [Design document](docs/lab2-design.md)
- [Actual program output](docs/lab2-output.txt)
- [Performance results and plots](docs/performance/results.md)
- [Raw measurements](docs/performance/raw.csv), [statistical summary](docs/performance/summary.csv), [experiment metadata](docs/performance/metadata.json)
- [Benchmark methodology](docs/performance/README.md)
- [Catalog replication](docs/catalog-replication.md), [order replication](docs/order-replication.md), [cache consistency](docs/cache.md)
- [Verification and code review](docs/lab2-review.md)

The verified implementation passed 125 automated tests, 78 Lab 2 container checks and 17 Lab 1 container checks. All three benchmark configurations passed consistency assertions and produced 960 measured latency samples. Repeated lookup mean latency decreased from 4.526 ms to 1.233 ms with caching (72.8% reduction).

[Regression tests](https://github.com/Abdulrhman-Sawalmeh/bazar-online-bookstore/actions/runs/49605689140) | [Docker verification](https://github.com/Abdulrhman-Sawalmeh/bazar-online-bookstore/actions/runs/49605689304) | [Performance experiments](https://github.com/Abdulrhman-Sawalmeh/bazar-online-bookstore/actions/runs/49605558148)

The protocol requires fixed primaries, persistent databases and one frontend process. No automatic failover or full distributed transaction guarantee is claimed.

---

## Lab 1 baseline instructions

Distributed and Operating Systems — Fall 2026  
Lab 1: A Multi-tier Online Book Store

A lightweight distributed bookstore built with Python, Flask, SQLite, HTTP REST and Docker Compose. The implementation contains exactly four initial books in two topics and three independent services.

## Architecture

| Service | Host port | Responsibility | Storage |
| --- | ---: | --- | --- |
| Frontend | 5000 | Public search, info and purchase API | None |
| Catalog | 5001 | Book lookup, inventory and prices | SQLite, catalog_data |
| Order | 5002 | Purchase workflow and completed orders | SQLite, order_data |

The frontend forwards search and info requests to the catalog and purchases to the order service. The order service queries and updates the catalog over REST. Inventory transactions prevent negative stock and overselling. All services return JSON and can be configured with independent service addresses.

## Quick start (Docker)

Prerequisites: Docker Desktop in Linux container mode or Docker Engine with Compose v2. Run these commands from the repository root:

```sh
docker compose up --build -d --wait
docker compose ps
```

The three services should report healthy. Ports are bound to localhost. Example requests (use `curl.exe` instead of `curl` in Windows PowerShell):

```sh
curl "http://localhost:5000/search/distributed%20systems"
curl "http://localhost:5000/search/undergraduate%20school"
curl "http://localhost:5000/info/2"
curl -X POST "http://localhost:5000/purchase/2"
curl "http://localhost:5002/orders"
```

Example purchase response includes the message `bought book RPCs for Noobs`, the item ID, price and a unique order ID.

### Update inventory or price

From PowerShell:

```powershell
Invoke-RestMethod -Method Put -Uri "http://localhost:5001/update/2" -ContentType "application/json" -Body '{"quantity_delta":2,"price":60}'
```

From Bash:

```sh
curl -X PUT "http://localhost:5001/update/2" -H "Content-Type: application/json" -d '{"quantity_delta":2,"price":60}'
```

Positive deltas replenish stock; negative deltas reduce stock. Price and quantity can be updated separately or together.

### Service logs and shutdown

```sh
docker compose logs --no-color
docker compose down
```

Normal shutdown retains both database volumes. Only if you intentionally want to erase the stored catalog changes and order history, run `docker compose down -v`.

## REST API

| Service | Method | Path |
| --- | --- | --- |
| Frontend | GET | /search/<topic> |
| Frontend | GET | /info/<id> |
| Frontend | POST, PUT | /purchase/<id> |
| Catalog | GET | /search/<topic> |
| Catalog | GET | /info/<id> |
| Catalog | POST, PUT | /update/<id> |
| Order | POST, PUT | /purchase/<id> |
| Order | GET | /orders |
| All | GET | /health |

Typical status codes: 200 success, 400 invalid input, 404 missing item, 409 insufficient stock, 502 upstream failure, 503 uncertain order state or unavailable order storage.

## Local development and tests

Python 3.12 is recommended. From the repository root:

```sh
python -m pip install -r requirements.txt
python -m pytest -q
```

To start services without Docker, open three terminals at the repository root, then run one command in each terminal in this order:

```sh
python -m catalog
python -m order
python -m frontend
```

Default service addresses use localhost and databases are stored under the ignored `data/` directory. Configure `CATALOG_URL`, `ORDER_URL`, `CATALOG_DB_PATH`, `ORDER_DB_PATH` and `PORT` as needed for separate machines. Do not run a local deployment alongside the Docker deployment on the same ports.

## Reproduce the full acceptance run

Stop any running deployment on host ports 5000–5002, then run:

```sh
python scripts/verify.py
```

The verifier uses a distinct Compose project with fresh volumes, checks all three services from the host, exercises concurrent purchases, recreates the containers to check persistence, prints service logs, and cleans up only its own resources.

## Submission and verification evidence

- [Assignment acceptance criteria](docs/lab1-acceptance.md)
- [Design document](docs/design_document.md)
- [Recorded program output](docs/output.txt)
- [Verification instructions and known limitations](docs/verification.md)
- [Successful GitHub Actions run](https://github.com/Abdulrhman-Sawalmeh/bazar-online-bookstore/actions/runs/48416093115)

The verified implementation passed 69 automated tests and the Docker acceptance suite. The archived run demonstrates four books, search and lookup, purchase, restock, price update, prevention of overselling and data persistence across container recreation.

## Scope and limitations

Lab 1 intentionally uses a single frontend, catalog and order service. No cache or replication is required here. The application is intended for a local coursework demonstration. Inventory updates are atomic within SQLite, but purchase completion spans two databases. Ambiguous writes are recorded rather than retried automatically; exactly-once purchase execution and automatic reconciliation are not guaranteed. See the design document for details and possible extensions.
