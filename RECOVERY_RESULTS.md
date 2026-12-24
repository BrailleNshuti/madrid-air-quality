# Recovery test results

Passed 16 December 2026 on Docker Desktop (Linux engine 29.9.3), Compose 5.7.0, Python 3.12.12 and MongoDB 8.0.17.

| Check | Observed result |
|---|---|
| Reporting unit tests | 2 passed |
| Forced crash after two batches | Exit 73; 4,000 committed slots; report refused |
| Two full replays | 558,528 stored slots after each; independent audit passed |
| Forced crash on previously completed data | Previous completion did not authorize a report |
| Active load | Report refused while the exclusive lock was held |
| MongoDB stopped and restarted | Importer retried, completed, and passed the independent audit again |

Audit: 558,528 slots, 549,040 valid readings; 4,347 qualifying, 18 insufficient, and 3 absent NO2 station-days. A separate positional CSV parser verified individual stored records and all report rows. Run ./test-recovery.ps1 to reproduce the suite.

These checks exercise a single Docker host with persistent MongoDB storage.
