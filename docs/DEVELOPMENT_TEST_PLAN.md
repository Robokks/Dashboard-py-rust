# Development and Verification Plan
Status: planning, no implementation/test/build completed.
## Staged delivery
0. SRS/SDD/interfaces/data/UI baseline and site-specific open items.
1. Rust core workspace, typed contracts, engine queues/metrics, Python desktop/API skeleton, modern UI design system.
2. SLMP adapter and deterministic PLC simulator (telegram/fault/report/requests, delay/disconnect/ACK consumption); S7 adapter provision.
3. MySQL schema/migrations, request journal, transaction/repeat allocation/rollover/backup.
4. Barcode worker, profile mapping, download validation, timestamp/ACK state machine.
5. TDMS regular and critical, independent post-trigger/file rollover, manifest/recovery.
6. Fluid desktop UI: login, main, trends, 5x5 digital, saved configs.
7. Fault and Excel-driven popup behavior/media/live values.
8. Tag/test configuration, user management and backend permissions.
9. Reports/TDMS viewers and exports, diagnostics/traceability.
10. Integration, fault injection, security audit, endurance and installer validation.
## Acceptance matrix
| Requirement | Minimum acceptance test |
|---|---|
| 01,03 | simulator poll/read/write typed scalar/array, heartbeat stale, retry/reconnect, exact status and modes |
| 02,11,17 | manual selected blocks and automatic recipe; invalid length/type/address blocks write; partial failure visible; optional model |
| 04 | multi faults, unknown ID, Exit/reopen, new fault update, ACK Boolean, clear only on valid PLC data, one snapshot per occurrence |
| 05 | repeated serial increments, concurrent inserts unique, DB failure no ACK, committed record reused after ACK failure |
| 06 | command 6 one current snapshot, ACK=6 after commit, rollover at simulated threshold/year, cross-schema report lookup |
| 07,21 | login, role override, hidden controls, API direct unauthorized requests denied, audit and protected secrets |
| 08 | critical starts before scan, regular waits for master, post-trigger each, 3600s retention, file split and crash recovery, no mix |
| 09 | serial-only, two scans, auto routing, manual/mixed entry, COM disconnect/reconnect, cancelled requests no stale ACK |
| 10 | header/top toolbar, no start/stop, status mapping, interlock blink, trend config restart, digital exactly 25, fluid resize |
| 12 | ID/step trigger, image/video/values, OK/reject different writes, stay open after ACK, close on trigger change/fault/OFF |
| 13 | independent intervals/size/path/enable/post-trigger, persistence and barcode mapping |
| 14,22,23 | tracking across engines, timings/overrun/errors/queues, raw/decoded views, resource monitoring, bounded audit |
| 15,19 | shutdown and GUI/core restart, ACK retry and readback, fast PLC consumption, duplicate prevention, obsolete requests |
| 16 | both report searches, right panel, general info, all referenced data, valid Excel/PDF |
| 18 | channel/sample selection, graph/table, segments, XLSX/TXT, large file bounded memory |
| 20 | verified backup/restore drill, failure recovery, no auto delete |
| 24 | clean Windows install, upgrade same path, preserve config/data, offline launch, no browser chrome |
| 25 | full traceability, simulator and actual PLC qualification, recorded evidence |
## Performance qualification
Proposed 50ms polling, 100ms display, 250ms ordinary UI response, 168h endurance, no silent sample loss, no duplicate committed requests, bounded memory/disk. Test actual tag counts, rates, report sizes and concurrent viewer/export load. Measure p50/p95/p99/max latency, jitter, missed deadlines, CPU/RAM, file write, DB queue. Benchmark Rust vs Python where relevant rather than assuming speedup. Hardware and Windows are not hard real-time. 
## CI and release
Rust fmt/clippy/test, Python lint/types/pytest, frontend lint/unit/build, schema validation, MySQL integration, simulator integration and Windows GUI smoke with screenshots. Dependency/license/security scans and secret scan. Build EXE and installer only after gates; version artifacts and include checksums/release notes. Hardware acceptance and recovery drill required for production signoff.
Proposed repository layout: core/ (Rust), desktop/ (Python), frontend/ (web), contracts/ (protobuf), simulator/, config/examples/, migrations/, tests/, docs/, installer/, .github/workflows/. Production credentials and customer files excluded. No implementation claim in README until evidence exists.
