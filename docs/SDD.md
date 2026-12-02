# Software Design Description — v1.0
Proposed implementation architecture; benchmark before freezing language boundaries.

```mermaid
flowchart TD
 UI[Embedded web UI / Python desktop] <-->|WebSocket / local API| API[FastAPI]
 API <-->|Authenticated local gRPC| CORE[Rust core / PLC engine]
 CORE <--> PLC[SLMP PLC / S7 adapter]
 CORE <--> SER[Serial barcode worker]
 CORE --> LOG[Isolated TDMS worker]
 CORE <--> DB[Isolated MySQL worker]
 CORE --> DIAG[Diagnostics / event bus]
 LOG --> FILE[TDMS storage]
 DB --> MYSQL[MySQL]
 DIAG --> API
```

## Four logical engines and ownership
PLC R/W: native Rust executable; sole owner of connection, scheduling, bulk reads, writes, data decoding, retry, heartbeat and quality. Fault, command, barcode and workflow state machines are supporting modules. One serialized write lane per PLC; prioritize polling, bound transaction time, schedule retries without sleeping in poll loop. S7 interface adapter; no claim of full S7 support until verified.
Screen Update: Python/FastAPI + PySide6 embedded web runtime with TypeScript/HTML/CSS. WebSocket pushes coalesced latest state; GUI never directly connects PLC. User roles checked on all actions.
Datalogger: separate worker; Rust bounded circular buffer where useful, Python TDMS library initially, verify format and throughput. Regular and critical independent writers. No expensive serialization on PLC poll task.
Database: separate Python worker initially; pooled MySQL connections, atomic operations, durable command state, rollover registry, backups and history. Never block PLC polling.
Process isolation preferred to large DLL. Small Rust libraries may be reused through stable FFI/PyO3 after benchmarks. Separate process supervisor handles failures; GUI restart does not silently terminate acquisition. No auto-replay of physical actions without validating live PLC state.

## Data and scheduling
Immutable snapshot: sequence number, monotonic acquisition time, UTC time, tag schema version, quality, decoded fields. Separate report and fault block timestamps; capture most recent valid blocks for an event with age/skew validation. Coherent PLC snapshot or sequence counter recommended when required; no false claim of atomic multi-block reads. Stale values visibly marked. PLC polling 50ms, display 100ms initial targets. Use monotonic scheduling, record overrun, actual period and duration separately. Database event driven. UI latest-value coalescing permitted; data logger queue must explicitly signal gaps/overload. Use bounded queues, backpressure, per-request deadlines and cancellation tokens. Do not invent samples at faster rate than PLC acquisition; mark repeated/stale if configured.
IPC: versioned protobuf for snapshots, requests, responses, diagnostics; local authenticated endpoints, no remote access by default. Shared memory optional only after profiling; use typed schemas. Track correlation ID across all engines.

## Test lifecycle
```mermaid
stateDiagram-v2
 [*] --> Idle
 Idle --> WaitingBarcode: Sequence ON / critical start
 WaitingBarcode --> Downloading: command 1 and valid component
 Downloading --> WaitingTimestamp: recipe and IDs verified / ACK
 WaitingTimestamp --> Running: command 2 committed / timestamp and ACK
 Running --> Running: command 6 snapshot commit / ACK 6
 Running --> PostTrigger: Sequence OFF
 PostTrigger --> Idle: flush after configured durations
 WaitingBarcode --> Idle: Sequence OFF / cancel
 Downloading --> Idle: Sequence OFF / cancel
```
Fault is an independent state/event, not an automatic stop command. Close sequence instruction/barcode popups and cancel stale actions on faults. Recording follows configured sequence/post-trigger rules, not fault alone. Keep immutable test context per run; do not mix new tests with previous post-trigger files.

## Request state machine
Received -> validated -> executing -> committed (where applicable) -> ACK pending -> write verified -> consumed -> complete. Failure/timeout/reconnect -> revalidate -> bounded retry or explicit failed state. Persist request key + original payload/result + ACK state. For ACK retries never reinsert DB or regenerate repeat/timestamp. Before retry check PLC consumption and request identity; readback alone does not guarantee PLC consumed write. No exactly-once claim across restarts without unambiguous PLC identity/contract. Sequence cancellation prevents new queued writes; in-flight writes may already have reached PLC, record uncertain outcome and reconcile.

## Configuration
Load external XLS/CSV with strict schema and version; separate source values vs address maps. Stage/validate all download blocks before transfer; require PLC permissive for manual writes, PLC staging/commit handshake recommended for multi-block atomic activation. If partial write, report exact block and do not claim success; PLC owns safe activation. Config reload at safe state; atomic save and previous revision. Fault/step/interlock lookup tables cached.
Popup manager keyed by trigger kind/value and sequence context; open/close driven by PLC state, buttons disabled while pending, media stopped on close; no closure on button ACK or video end. Fault overrides. Unknown fault ID visible.
Diagnostics: operation code vs unique correlation ID, nonblocking metrics, bounded event log and health monitor; no independent polling. Mask credentials.
Security: no direct browser PLC access, authenticated API/IPC, role checks, write allowlists, protected credentials, audited changes. Keep safety in PLC. 

## Revision: universal architecture
Database Engine uses storage adapter boundary for MySQL, Microsoft SQL Server and SQLite simulation; project profile controls display and engine configuration. See UNIVERSAL_PLATFORM.md. SQL Server production migrations and rollover remain to be qualified.
