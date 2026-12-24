# Madrid air-quality batch ingestion

An academic data engineering portfolio prototype for reliable batch ingestion. A municipal planner can compare daily NO2 means and valid-hour counts for Madrid's 24 stations with NO2 records. No readings means absent. Fewer than 18 valid hours means insufficient. The threshold is a prototype rule. Source flags and local date/hour slots are preserved, including the invalid H03 slot on 31 March.

The application loads a fixed, openly licensed source archive into MongoDB, verifies its stored data and returns station-day results as JSON. It is the data layer for a possible planning dashboard; a dashboard or alerting service is not included.

## Data flow

```mermaid
flowchart LR
    A["Pinned Madrid ZIP"] --> B["Verified byte snapshot"]
    B --> C["2,000-slot replacement upserts"]
    C --> D[(MongoDB slots)]
    D --> E["Full source readback"]
    E --> F["Completed manifest"]
    B --> G["Verified NO2 report"]
    D --> G
    F --> G
    B --> H["Independent positional audit"]
    D --> H
    F --> H
```

The manifest is a gate, not proof on its own: both report and audit verify current decoded records against the pinned source.

## Run locally

Requires Docker with Linux containers and the Compose plugin. The MongoDB port is accessible only within the Compose network.

```powershell
docker compose up --build --abort-on-container-exit --exit-code-from app
docker compose up -d --wait mongo
docker compose run --rm app report
docker compose run --rm app audit
```

From PowerShell 7 (`pwsh`), run `./test-recovery.ps1` for the isolated integration test. It creates a unique Compose project and deletes only its own test containers and volumes. The test hard-exits after two committed batches, checks 4,000 stored slots and report refusal, replays twice, audits every record, then tests an interrupted repeat load and a real MongoDB stop/restart. It rejects numeric and nonnumeric stored values and a missing field, then deliberately inserts an unexpected slot, checks that the loader refuses and reporting remains blocked, and explicitly removes only that test slot before the final replay. The report should contain 4,347 qualifying, 18 insufficient and 3 absent station-days.

The full native recovery validation at the preceding release covered 17 unit tests, real full-archive recovery, interrupted reload, database restart, malformed stored documents and a stray record. See [validation and reproducibility](VALIDATION.md). The earlier [16 December recovery results](RECOVERY_RESULTS.md) are preserved separately.

### Lightweight unit checks

The unit workflow builds the existing pinned Docker image and runs Python's 18-test unit suite with networking disabled. No running MongoDB, external data download, deployment or secrets are needed for the test container. The initial image and package acquisition may require internet access. Reproduce locally with Docker:

```sh
docker build --load --pull --tag madrid-unit-ci .
docker run --rm --pull never --network none --entrypoint python madrid-unit-ci -m unittest -v
```

This is deliberately separate from the full MongoDB recovery test, which requires PowerShell 7 and Docker Compose.

## Data dictionary

The reporting slice is **1 January through 30 June 2024**, inclusive (182 calendar days, including leap day). Each source CSV row specifies a sampling point, pollutant and local date plus 24 hourly value/flag pairs. The original hour numbering is retained; `slot` is a source slot, not a constructed UTC timestamp. The source marks H03 on 31 March invalid. The synthetic noise fixture has its own explicit UTC timestamp contract and is not mixed with these slots.

| Stored field (`slots`) | Meaning |
|---|---|
| `_id`, `point` | Deterministic `sampling-point:date:slot` identity and original sampling-point code. |
| `station`, `metric` | Source station and integer pollutant code; metric 8 is NO2. |
| `date`, `slot` | Local ISO calendar date and source H01-H24 slot (integer 1-24). |
| `value`, `flag` | Original numeric string and source validity flag (`V`/`N`); flagged-valid values alone enter the mean. |
| `unit`, `payload` | `ug/m3` for NO2, null for other pollutants; empty payload object for Madrid slots. |

The report is a JSON array with `station`, `date`, `valid_hours`, `status` and `mean` (six-decimal string or null). `ok` requires at least 18 source-flagged-valid hours, `insufficient` means station-day records exist but coverage is below 18, and `absent` means no station-day records. It covers the 24 stations with NO2 observations across the pinned slice; it is not a health threshold or a generic all-pollutant report.

## Recovery and scope

- **Import:** Verify the pinned archive bytes once as an immutable snapshot before changing the manifest. Acknowledge `running`, write deterministic replacement upserts in 2,000-record batches, then read the whole dataset back before recording `complete`.
- **Read:** A Linux file lock excludes cooperative writers. Report verifies decoded field shape, types, keys, values and counts against the same source, and summarizes the verified NO2 rows. The separate positional audit verifies source records and the report independently before numeric aggregation. Full verification retains expected records and readback state in memory; this is not a constant-memory stream.
- **Retry:** Idempotent operations can be retried within a bounded reconnect window. A lost cursor restarts the entire load readback, report or audit; no partial report is published. A crash after `running` leaves reporting blocked until a full replay completes.
- **Recovery:** Missing or corrupt archive before import writes preserves the last good marker, but report still requires the correct archive. Unexpected extra slots fail closed: inspect a disposable copy or backed-up project database, establish provenance before explicit operator removal, then replay and audit. Unknown records are never automatically deleted.

MongoDB fits the flexible data model and offers a future path to replication and sharding. PostgreSQL JSONB is a viable local alternative and SQLite is simpler for an embedded workload. The shared lock is a single-host design, and the prototype makes no cluster, replica majority, power-loss durability or production availability claim. The retry window is 90 seconds from the operation start, not 90 seconds from the first failure; no retry starts at or after its deadline. This is not a hard operation timeout. The single-host lock coordinates trusted application writers; integrity checks validate decoded documents, not arbitrary external BSON writes. Base and database image digests and direct/transitive Python dependency versions are pinned for the tested environment; online package acquisition may still be needed.

## Second sensor (synthetic)

`sensors.py` adds a different sensor type, synthetic noise readings from `data/synthetic-noise.csv` (invented values, for the demo only). It has other fields (device, time, dB, position, battery), so they go inside `payload`; the key, upsert and read-back work the same way. Run `docker compose run --rm app demo-sensor`. The records live in their own `extras` collection, so the Madrid load, report and audit are not touched. The known six-column format is validated as a complete file before writes: exact header, row shape, unique identity, finite numeric values, latitude/longitude and battery ranges are checked. Readback also verifies canonical Boolean and integer types. UTF-8 BOM, CSV quotes and CRLF are supported; blank rows are rejected (including at the end of the file). Sound level is finite numeric only; no physical dB range is enforced. Device identifiers are case-sensitive ASCII with no spaces or colons. Timestamps normalize to UTC; offsets use hours 00–23 and minutes 00–59, and malformed offsets are rejected before Python parsing; the invented naive fixture is explicitly interpreted as UTC. Duplicate equivalent instants are rejected; unknown columns are rejected. An older demo using legacy naive keys must be inspected separately before migrating or starting a clean dedicated demo volume. Unexpected existing same-kind IDs and other-kind key conflicts are rejected before writes. A valid input replay is idempotent; database outage during a valid multi-row synthetic write is not claimed to be transaction-atomic. The unit tests check these input boundaries and readback guards. A shared collection and a combined report are not built.

## Data attribution

Ayuntamiento de Madrid, [Calidad del aire. Datos horarios desde 2001. 2024](https://datos.madrid.es/dataset/201200-0-calidad-aire-horario/resource/201200-0-calidad-aire-horario-zip), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The bundled ZIP is unchanged. The importer expands its first six monthly CSVs into hourly records and derives coverage and daily NO2 means. Source SHA-256: `f8b7f3090feafcb9175bcd4187e1cf14cc9c965c0baad3af8fcf9d843d326bcd`. The archive contains 558,528 hourly slots in scope, including 549,040 readings flagged valid by the source.

The municipal data license applies to the source dataset and derived content as applicable; it is not a license grant for the repository code. The noise CSV is an invented test fixture. No separate software license is declared.
