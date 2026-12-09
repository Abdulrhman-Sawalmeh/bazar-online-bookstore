# Lab 1 verification

## Automated tests

From the repository root with Python 3.12:

```sh
python -m pip install -r requirements.txt
python -m pytest -q
```

The suite covers catalog operations, invalid input, storage, purchase workflow,
transport failures, and frontend routing. HTTP integration tests start three
independent loopback HTTP servers using temporary SQLite files. No Docker is
required for these tests. A missing Flask dependency is not a valid full run.

## Docker acceptance test

Install Docker Engine or Docker Desktop with Compose v2. Stop any deployment
using host ports 5000–5002 before running the verifier. From the repository root:

```sh
python scripts/verify.py
```

The verifier creates a uniquely named Compose project, builds all three Linux
images, makes requests from the host, checks expected response codes and values,
submits eight concurrent purchase requests, recreates the containers while
retaining volumes, and compares persisted state. It prints HTTP results and
container logs, then removes only its own project and volumes.

To capture a submission record in PowerShell:

```powershell
python scripts/verify.py 2>&1 | Tee-Object -FilePath docs/output.txt
```

Check the exit code and the OVERALL RESULT line. Do not submit fabricated
output or use a previous project's measurements.

## Known limitations

SQLite transactions protect inventory against concurrent writes. A purchase
spans two independent databases, so loss of a response or a crash between
stock decrement and order completion can leave a pending or uncertain record.
The system does not automatically retry such writes or claim that a purchase
failed definitively. Automated reconciliation and client idempotency keys are
future improvements; full distributed atomicity is not claimed. Lab 1 has no
replication, caching, or frontend failover.

The local verification and container verification are separate: successful unit
tests alone do not establish that Docker deployment works.
