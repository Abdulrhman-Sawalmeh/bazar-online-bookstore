# Bazar.com — Lab 1 design document

**Course:** Distributed and Operating Systems, Fall 2026  
**Student:** Abdulrhman Sawalmeh  
**Scope:** Lab 1, Bazar.com: A Multi-tier Online Book Store

## 1. Overview and architecture

Bazar.com is a small distributed bookstore with three independent Python/Flask processes. Its two-tier design separates the public frontend from the catalog and order services. The frontend processes client requests and forwards them to the appropriate backend over HTTP. The backend services maintain independent SQLite databases and exchange JSON rather than sharing files or calling one another's Python functions.

```text
Host client
    |
    | HTTP / JSON
    v
Frontend :5000
    |                         |
    | search / info           | purchase
    v                         v
Catalog :5001 <------------- Order :5002
    |       info / update         |
    v                             v
catalog.db                    orders.db
```

Each service runs in its own Linux container, with a shared Docker Compose network. Catalog and order have separate named volumes. The frontend has no database. The host can access the three services through localhost ports 5000, 5001 and 5002. Environment variables configure the upstream URLs, ports and database paths, so the services can also run on separate machines. The same Dockerfile builds three different images containing only the relevant service code.

## 2. Catalog service

The catalog starts with exactly four books and two topics:

| ID | Title | Topic | Initial stock | Price |
| --- | --- | --- | ---: | ---: |
| 1 | How to get a good grade in DOS in 40 minutes a day | distributed systems | 5 | 45 |
| 2 | RPCs for Noobs | distributed systems | 5 | 50 |
| 3 | Xen and the Art of Surviving Undergraduate School | undergraduate school | 4 | 65 |
| 4 | Cooking for the Impatient Undergrad | undergraduate school | 3 | 35 |

Stock and prices are sample values. The catalog stores item IDs, titles, topics, quantities and integer prices. Startup creates the schema and inserts missing initial rows without overwriting existing inventory. Search is case-insensitive and returns IDs and titles in ID order. Item lookup returns title, quantity and price. Updates accept a signed quantity delta, a nonnegative price, or both.

Each request opens its own SQLite connection. WAL mode allows reads while a write transaction is active. The inventory update uses BEGIN IMMEDIATE before reading stock; the transaction validates the new quantity, updates the row, and commits. Insufficient stock, nonexistent items and invalid values are rejected. A failed combined price and stock update rolls back completely. Database constraints provide an additional safeguard against negative values.

## 3. Order service and purchase flow

A client purchases a book by sending a POST request to the frontend. The frontend forwards it to the order service. The order service queries the catalog by item ID and rejects missing or unavailable books. It then records a durable purchase intent with a unique order ID, timestamp and pending status. Next, it sends a stock decrement of one to the catalog. The catalog rechecks availability inside its write transaction, which prevents simultaneous buyers from overselling the book even when their initial lookups saw the same quantity.

After successful decrement, the order service marks the record completed using the price returned by the catalog update. It returns a JSON success response with the message "bought book" followed by the title. Completed orders are available through GET /orders. Definitively rejected attempts are not included in the completed order list. If a write reply is lost or the final order database update fails, the service retains an uncertain or pending attempt for investigation rather than automatically repeating a possibly committed decrement.

## 4. REST interfaces and request handling

| Service | Method | Endpoint |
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

The frontend encodes topic names for transport and preserves backend JSON responses and HTTP status codes. Missing books return 404, stock conflicts return 409, and malformed updates return 400. Transport failures return a JSON gateway error. Requests use timeouts and do not automatically follow redirects or retry stock-changing operations. Flask's threaded servers allow concurrent requests. Service logs record operations and successful purchase messages.

## 5. Design tradeoffs, limitations and extensions

Flask keeps the service implementation lightweight and makes HTTP interfaces straightforward. SQLite avoids a separate database server, while named volumes preserve state when containers are removed and recreated. SQLite serializes catalog writes, which is appropriate for a four-book store but limits high-volume write throughput. Integer prices simplify validation but do not represent fractional currency; integer minor units could be introduced if needed.

The frontend is a single entry point and there is one instance of each backend. A stopped service can interrupt its dependent operations. Health checks order container startup but are not a guarantee of ongoing availability. The current Flask development server is suitable for this coursework demonstration, not public production deployment. The service ports are bound to the host loopback interface; authentication and external exposure are outside Lab 1.

A purchase spans separate databases. Catalog decrement and order completion are not one distributed transaction. A crash or lost response between these operations can leave a pending or uncertain order with reduced stock. A client that retries an ambiguous purchase can create another purchase. These are known limitations, not guarantees of exactly-once behavior. A possible extension is to attach a durable idempotency key to each purchase, record the corresponding catalog mutation atomically, and reconcile pending orders using that key. Replication, coordinated writes and cache invalidation are separate Lab 2 concerns.

## 6. Running and verification

Install Docker Desktop or Docker Engine with Compose v2 and use the repository root:

```sh
docker compose up --build -d --wait
docker compose ps
curl "http://localhost:5000/search/distributed%20systems"
curl "http://localhost:5000/info/2"
curl -X POST "http://localhost:5000/purchase/2"
docker compose logs --no-color
docker compose down
```

The final command removes containers but retains database volumes. For a fresh demonstration, remove the volumes only if their data is no longer needed.

For the full automated checks, install the Python requirements and run `python -m pytest -q`. With host ports 5000–5002 free, run `python scripts/verify.py` to build a separate Compose project, issue requests from the host, check concurrent purchases, recreate containers and verify persisted data.

The verified implementation at commit `401cc0b39c4dbf8dca85616bc0a463e2716949c8` passed 69 pytest cases in 4.92 seconds and the Docker acceptance run. Eight concurrent requests for a book with three copies yielded exactly three successful purchases and five conflicts. The final stock was zero. All four completed orders, the updated price and inventory survived container recreation. The original console output is archived in [output.txt](output.txt), and the [GitHub Actions run](https://github.com/Abdulrhman-Sawalmeh/bazar-online-bookstore/actions/runs/48416093115) provides the source evidence. See [verification.md](verification.md) for detailed reproduction instructions.
