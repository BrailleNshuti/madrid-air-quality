# Madrid air-quality batch ingestion

An academic data engineering portfolio prototype for reliable batch ingestion. A municipal planner can compare daily NO2 means and valid-hour counts for Madrid's 24 stations with NO2 records. No readings means absent. Fewer than 18 valid hours means insufficient. The threshold is a prototype rule. Source flags and local date/hour slots are preserved, including the invalid H03 slot on 31 March.

The application loads a fixed, openly licensed source archive into MongoDB, verifies its stored data and returns station-day results as JSON. It is the data layer for a possible planning dashboard; a dashboard or alerting service is not included.

## Run locally

Requires Docker with Linux containers and the Compose plugin. The MongoDB port is accessible only within the Compose network.

```powershell
docker compose up --build --abort-on-container-exit --exit-code-from app
docker compose up -d --wait mongo
docker compose run --rm app report
docker compose run --rm app audit
```

From PowerShell 7 (`pwsh`), run `./test-recovery.ps1` for the isolated integration test. It creates a unique Compose project and deletes only its own test containers and volumes. The test hard-exits after two committed batches, checks 4,000 stored slots and report refusal, replays twice, audits every record, then tests an interrupted repeat load and a real MongoDB stop/restart. It rejects numeric and nonnumeric stored values and a missing field, then deliberately inserts an unexpected slot, checks that the loader refuses and reporting remains blocked, and explicitly removes only that test slot before the final replay. The report should contain 4,347 qualifying, 18 insufficient and 3 absent station-days.

The latest validation covers 17 unit tests, real full-archive recovery, interrupted reload, database restart, malformed stored documents and a stray record. See [validation and reproducibility](VALIDATION.md). The earlier [16 December recovery results](RECOVERY_RESULTS.md) are preserved separately.

## Recovery and scope

The importer checks the pinned archive before changing an existing manifest, then acknowledges a running manifest before writing, and uses deterministic replacement upserts in 2,000-record batches. It reads and verifies the archive bytes once per command, uses that immutable snapshot for parsing, and reads back the batch result as a full dataset before completing the manifest. A Linux file lock excludes cooperative writers and protects a report for its read. Ordinary reporting verifies the exact decoded document fields, types, keys, values and counts against the pinned archive and derives output from those same verified NO2 rows. The separate positional audit verifies the source and report independently; the extra verification costs time and memory. The audit evaluates the report only after the independent raw-row comparison succeeds, so a malformed stored reading is refused before numeric aggregation. On a database outage, idempotent operations can be retried within a bounded reconnect window. A lost read cursor restarts the entire load readback, report or audit from the beginning; no partial report is published. A process crash after a running marker releases the lock and leaves reporting blocked until a full replay completes. A rejected or missing archive before any write preserves the last good marker. Reporting still requires the correct pinned archive, so restore that file if it is unavailable. An unexpected extra slot fails closed: inspect the reported key in a disposable copy or backed-up project database and establish its provenance before any explicit operator removal; replay and audit afterward. No automatic deletion of unknown records.

MongoDB fits the flexible data model and offers a future path to replication and sharding. PostgreSQL JSONB is a viable local alternative and SQLite is simpler for an embedded workload. The shared lock is a single-host design, and the prototype makes no cluster, replica majority, power-loss durability or production availability claim. The retry window is 90 seconds from the operation start, not 90 seconds from the first failure; no retry starts at or after its deadline. This is not a hard operation timeout. The single-host lock coordinates trusted application writers; integrity checks validate decoded documents, not arbitrary external BSON writes. Base and database image digests and direct/transitive Python dependency versions are pinned for the tested environment; online package acquisition may still be needed.

## Second sensor (synthetic)

`sensors.py` adds a different sensor type, synthetic noise readings from `data/synthetic-noise.csv` (invented values, for the demo only). It has other fields (device, time, dB, position, battery), so they go inside `payload`; the key, upsert and read-back work the same way. Run `docker compose run --rm app demo-sensor`. The records live in their own `extras` collection, so the Madrid load, report and audit are not touched. The known six-column format is validated as a complete file before writes: exact header, row shape, unique identity, finite numeric values, latitude/longitude and battery ranges are checked. Readback also verifies canonical Boolean and integer types. UTF-8 BOM, CSV quotes and CRLF are supported; blank rows are rejected (including at the end of the file). Sound level is finite numeric only; no physical dB range is enforced. Device identifiers are case-sensitive ASCII with no spaces or colons. Timestamps normalize to UTC; offsets use hours 00–23 and minutes 00–59, and malformed offsets are rejected before Python parsing; the invented naive fixture is explicitly interpreted as UTC. Duplicate equivalent instants are rejected; unknown columns are rejected. An older demo using legacy naive keys must be inspected separately before migrating or starting a clean dedicated demo volume. Unexpected existing same-kind IDs and other-kind key conflicts are rejected before writes. A valid input replay is idempotent; database outage during a valid multi-row synthetic write is not claimed to be transaction-atomic. The unit tests check these input boundaries and readback guards. A shared collection and a combined report are not built.

## Data attribution

Ayuntamiento de Madrid, [Calidad del aire. Datos horarios desde 2001. 2024](https://datos.madrid.es/dataset/201200-0-calidad-aire-horario/resource/201200-0-calidad-aire-horario-zip), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The bundled ZIP is unchanged. The importer expands its first six monthly CSVs into hourly records and derives coverage and daily NO2 means. Source SHA-256: `f8b7f3090feafcb9175bcd4187e1cf14cc9c965c0baad3af8fcf9d843d326bcd`. The archive contains 558,528 hourly slots in scope, including 549,040 readings flagged valid by the source.

The municipal data license applies to the source dataset and derived content as applicable; it is not a license grant for the repository code. The noise CSV is an invented test fixture. No separate software license is declared.
