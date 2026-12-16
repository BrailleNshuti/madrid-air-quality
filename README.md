# Madrid air-quality batch ingestion

DLBDSEDE02 Task 1 prototype. A municipal planner can compare daily NO2 means and valid-hour counts for Madrid's 24 stations with NO2 records. No readings means absent. Fewer than 18 valid hours means insufficient. The threshold is a prototype rule. Source flags and local date/hour slots are preserved, including the invalid H03 slot on 31 March.

## Run locally

Requires Docker with Linux containers and the Compose plugin. The MongoDB port is accessible only within the Compose network.

```powershell
docker compose up --build --abort-on-container-exit --exit-code-from app
docker compose up -d --wait mongo
docker compose run --rm app report
docker compose run --rm app audit
```

From PowerShell, run `./test-recovery.ps1` for the isolated integration test. It creates a unique Compose project and deletes only its own test containers and volumes. The test hard-exits after two committed batches, checks 4,000 stored slots and report refusal, replays twice, audits every record, then tests an interrupted repeat load and a real MongoDB stop/restart. The report should contain 4,347 qualifying, 18 insufficient and 3 absent station-days.

## Recovery and scope

The importer checks the pinned archive, acknowledges a running manifest before writing, and uses deterministic replacement upserts in 2,000-record batches. It reads back the batch result as a full dataset before completing the manifest. A Linux file lock excludes other writers and protects a report for its entire read. On a database outage, acknowledged operations can be retried within a bounded window. A process crash releases the lock and leaves reporting blocked until a full replay completes.

MongoDB fits the flexible data model and offers a future path to replication and sharding. PostgreSQL JSONB is a viable local alternative and SQLite is simpler for an embedded workload. The shared lock is a single-host design, and the prototype makes no cluster or production availability claim.

## Data attribution

Ayuntamiento de Madrid, [Calidad del aire. Datos horarios desde 2001. 2024](https://datos.madrid.es/dataset/201200-0-calidad-aire-horario/resource/201200-0-calidad-aire-horario-zip), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The bundled ZIP is unchanged. The importer expands its first six monthly CSVs into hourly records and derives coverage and daily NO2 means. Source SHA-256: `f8b7f3090feafcb9175bcd4187e1cf14cc9c965c0baad3af8fcf9d843d326bcd`. The archive contains 558,528 hourly slots in scope, including 549,040 valid readings.
