# Validation and reproducibility

24 December 2026 — validation snapshot for this version’s unchanged executable source and data. A full real-archive run was completed on one Windows Docker Desktop host using Linux containers, Docker 29.9.3, Compose 5.7.0, PowerShell 7.7.0, Python 3.12.12 and MongoDB 8.0.17. Packages PyMongo 4.15.5 and dnspython 2.9.2 were installed in a fresh app build; base layers were cached. Installation can require internet access. This is not a second-machine, offline or production deployment claim.

## Reproduce

From a clean checkout, with Docker running and PowerShell 7 installed:

```powershell
pwsh -NoLogo -NoProfile -File ./test-recovery.ps1 -FreshBuild
```

The script creates and removes its own named Compose project and test data. Do not copy its deliberate database mutations into a live database.

| Check | Observed result |
|---|---|
| Unit tests | 10 passed |
| Synthetic sensor fixture | 8 records verified on two replays |
| Interrupted fresh load | Controlled process exit 73; 4,000 committed slots; report refuses incomplete state |
| Two complete replays | 558,528 raw slots each; independent full audit passes |
| Interrupted repeat load, concurrent paused loader | Different manifest and lock refusal reasons |
| MongoDB stop/restart | Retries, completed load and independent audit pass |
| Numeric and nonnumeric stored values, missing field | Report and audit reject each with controlled exit 2 |
| Unexpected stored slot | Loader rejects with exact ID; report stays blocked; unknown row retained; test-only explicit removal and replay restore expected data |
| Final daily report | 4,368 station-days: 4,347 qualifying, 18 insufficient, 3 absent |
| Final full audit | 558,528 raw slots, 549,040 valid readings; daily results agree |

The full run exited 0. The independent audit parses the original archive positionally rather than trusting the stored report. A previous 16 December run predates this version and is documented in [RECOVERY_RESULTS.md](RECOVERY_RESULTS.md). The single-host lock and bounded retry do not establish distributed consistency, exactly-once delivery, arbitrary concurrent-writer safety or power-loss durability.

## Tested file integrity

SHA-256 of exact file bytes for the executable/data/configuration and preserved historical evidence below. Text-only README/validation additions are not part of this runtime hash list; checkout attributes preserve the reviewed bytes.

```text
d5d47ae12fb0ac2e5697af9d0c0708c6d9d17d2a26d60bd39bbb1aa1ad3e4516  .dockerignore
862263fa1f46c20f0d1e4dac5ffcc75abd55c08211b2c3864c5f8764b9d87793  .gitignore
a483c09c9a7ae0dbdc2865513e2e5deca345db5f85f2888a64cb7eeba2d0c4cb  Dockerfile
9d29106d836b603c3559fd247c82c6feda8b5baba1289a94caa1e6424660483c  RECOVERY_RESULTS.md
e0228d1701ed71ec0fa56688cbe3a4cf6ac2cf1dc522c12c1eb53599414dc47f  audit.py
4589901a233ac05d2283a68202e96aec014c8bc9e070c286b0e10d89602ba9c1  compose.yaml
f8b7f3090feafcb9175bcd4187e1cf14cc9c965c0baad3af8fcf9d843d326bcd  data/madrid-2024.zip
8f0ed684c672eea8431f84a6f0566a6f23b03df19daf7209f2b3e3ddb0e97a81  data/synthetic-noise.csv
90f513cc201ac1bb4af9a29f8f96f8335f682a80b5ace1e7a11c75aaa8f8eaf5  pipeline.py
5e0191d3290003bce953aee2ec86e5ca8daf060a7d5a88783b51180b847a03ec  requirements.txt
b48d9def421cb261b32891dacd93352b47e476942f5dfe58f14606eeeaa1fbda  sensors.py
7fa565ec52a0aa00e03a410a75a903932db03452e9ee37fab4e0f589a2e16fab  test-recovery.ps1
33d99b07bc693ec1e6a6b8387c4206f27bdc6a5b2021855885446de5f06f81d4  test_pipeline.py
ab63d09614f7e2eb97218e01107a12d723b6c5fc6a0c0acdca585e83362d841f  test_sensors.py
```
