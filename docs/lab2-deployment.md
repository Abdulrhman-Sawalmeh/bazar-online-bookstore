# Lab 2 — five-container deployment

Use the lab2 branch and Docker Desktop in Linux-container mode (or Docker Engine with Compose v2). Python 3.12 and the project requirements are needed for the host verifier. Lab 1's docker-compose.yml and its original ports are unchanged.

## Services

| Service | Host URL | Internal URL | Persistent volume |
| --- | --- | --- | --- |
| Frontend | http://localhost:5100 | http://frontend:5000 | lab2_fences |
| Catalog primary | http://localhost:5101 | http://catalog1:5001 | lab2_catalog1 |
| Catalog secondary | http://localhost:5102 | http://catalog2:5001 | lab2_catalog2 |
| Order primary | http://localhost:5103 | http://order1:5002 | lab2_order1 |
| Order secondary | http://localhost:5104 | http://order2:5002 | lab2_order2 |

The four backend databases and frontend fence metadata have separate persistent volumes. Cached book values remain exclusively in frontend memory. Host ports bind to loopback; internal HTTP communication uses Docker service names. The five-service file uses the existing shared Dockerfile and runs each service as a non-root process.

## Start and reconcile

Run from the repository root (use curl.exe in Windows PowerShell):

```sh
docker compose -f docker-compose.lab2.yml -p bazar-lab2 up --build -d --wait
docker compose -f docker-compose.lab2.yml -p bazar-lab2 ps
curl -X POST http://localhost:5101/replica/reconcile
curl -X POST http://localhost:5103/replica/reconcile
```

The health checks verify process liveness, not replica agreement. Explicit reconciliation before the demonstration verifies the primary can synchronize its secondary. There is no circular startup dependency: catalog callbacks contact the frontend only during operations, after startup.

## Demonstrate the system

```sh
curl http://localhost:5100/search/distributed%20systems
curl http://localhost:5100/search/undergraduate%20school
curl http://localhost:5100/search/spring
curl -i http://localhost:5100/info/2
curl -i http://localhost:5100/info/2
curl -X POST -H "Idempotency-Key: demo-1" http://localhost:5100/purchase/2
curl -i http://localhost:5100/info/2
curl http://localhost:5101/info/2
curl http://localhost:5102/info/2
curl http://localhost:5103/orders
curl http://localhost:5104/orders
curl http://localhost:5100/cache/stats
```

The first fresh lookup is a MISS and the second is a HIT. A successful purchase evicts the cached item; the following lookup is a MISS containing updated stock. Replaying demo-1 for the same book returns the existing order instead of decrementing again. Use a different key for a new purchase. To compare cached and uncached requests, use /info/2?cache=off. For a deployment with caching disabled, set LAB2_CACHE_CAPACITY=0 before starting it; the fence registry and invalidation callbacks remain configured.

## Automated acceptance

Stop the regular Lab 2 deployment (or otherwise free ports 5100–5104), then run:

```sh
python -m pip install -r requirements.txt
python -m pytest -q
python scripts/verify_lab2.py
```

The verifier creates its own uniquely named Compose project with fresh volumes. It checks all five services, seven books, cache HIT/MISS/BYPASS behavior, replicated order history, idempotent purchase replay, updates through the secondary, concurrent stock decrements, recovery after a secondary outage, durable frontend fences, and persistence after container recreation. It collects the actual service logs and cleans up only its temporary project. The Lab 2 GitHub Actions workflow executes the same verifier and uploads its output.

## Stop or reset

```sh
docker compose -f docker-compose.lab2.yml -p bazar-lab2 logs --no-color
docker compose -f docker-compose.lab2.yml -p bazar-lab2 down
```

Normal shutdown retains all five volumes. Add -v only to intentionally erase this Lab 2 project's stored data. Never remove the frontend fence volume independently while a catalog write might be in progress. Do not expose replication, cache control or direct backend ports to untrusted callers.

The fixed-primary protocol favors consistency over availability; it does not provide automatic failover. For the precise guarantees and limits see [catalog replication](catalog-replication.md), [order replication](order-replication.md) and [cache invalidation](cache.md).
