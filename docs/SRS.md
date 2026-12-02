# Software Requirements Specification — v1.0 baseline
Status: requirements/design; not implemented. User-defined behavior takes priority over proposed engineering defaults. No site-specific addresses or production data included.

## REQ-01 PLC communication
Primary Mitsubishi SLMP; protocol adapter provision for Siemens S7. Continuous telegram, signed fault array and report blocks read; event-based writes for recipe, setup, calibration, component identifiers, timestamp, PC command ACK, separate fault ACK Boolean and configured popup actions. Configurable address, type, single/array count, byte/word order, polling, timeout and reconnect. PLC owns machine control and safety. Dashboard has no Start/Stop control.

## REQ-02 downloads
Top toolbar Download opens dialog: left checkboxes Profile, System Setup, Calibration; right profile dropdown; bottom Download. Any combination allowed. Read selected source values, validate all groups, execute configured PLC writes, show per-block progress, error, verification result. No success on partial failure. Automatic barcode-selected profile uses same download service. Manual parameter changes require appropriate role and PLC permissive state.

## REQ-03 telegram and commands
Telegram includes analog inputs, drive and machine parameters, Sequence ON, bench status (0 idle, 1 run, 2 fault), heartbeat, mode (0 auto, 2 manual, 3 maintenance; other values undefined), current step, interlock ID, popup ID, PC command, test runtime, rig operating time, cycle time and extensible tags. Commands 1 barcode, 2 timestamp, 6 General Performance snapshot. ACK 6 confirmed; ACK 1/2 proposed pending PLC interface. Continuously update cache; trigger commands once per distinct request.

## REQ-04 faults
Fault array all -1 means normal; any other signed value is fault ID. Display all active IDs and names; selected fault cause on left and remedies on right from XLS/CSV (Fault ID, name, cause, remedies). New faults update one window, automatically open on new occurrence; Exit hides without clearing; toolbar opens current list; all clear closes automatically. Fault ACK button writes separate Boolean; PLC controls clearing. Log each new fault ID with occurrence time and current telegram snapshot, not full cycle. No duplicate logging on sustained active ID. Unknown IDs visible. Communication loss is not fault clearance.

## REQ-05 Master Log
Command 2 captures current serial, part, optional model, operator, date/time, repeat, trial, unique number, timestamp number. Repeat increments for same original serial (first 0 proposed; subsequent _1, _2). Persist repeat allocation transactionally. Commit before writing same timestamp number and ACK to PLC. Add shift, start/end times, recipe revision, completion state and GP database references. Trial/unique/timestamp representation remain site interface parameters, not invented final rules.

## REQ-06 General Performance
Command 6 captures single current report and telegram snapshots, date/time, serial, repeat, trial, master reference. One record per distinct request. MySQL schema general_performance_<number>_<year>; rollover next database when size exceeds 1 GB, new year numbering from 1 proposed. Preserve old schemas. Store database number/year/name in master and map all schemas if one test spans multiple. Commit record and reference then write ACK integer 6 to dedicated PC ACK block; retry ACK without duplicate insert.

## REQ-07 users
Login first on desktop launch; successful login opens dashboard. Separate user management window; create any number of accounts subject to capacity, authority levels Operator/Supervisor/Admin, individual feature permissions, enable/disable, edit, password change/reset, audit. Hide unauthorized functions and enforce backend checks. Preserve historical operator identity. Protect active test context across user changes.

## REQ-08 TDMS logs
Regular: enabled + sequence ON + barcode/recipe/component writes completed + Master Log committed and repeat known; start after timestamp processing, not mere scan. Filename serial.tdms for first, serial_1.tdms etc for repeats; suffix _Part002 for split segments proposed. Record configured channels throughout active interval and configured post-OFF time; close safely. Critical: enabled + Sequence ON independent of barcode; circular latest one hour, continues configured post-OFF time, then retain final valid TDMS. Independent intervals, file size, paths, enable flags and post-trigger durations. No mixing tests across retrigger. File size vs one-hour capacity validated. Critical naming/restart retention design in DATA_DESIGN. Both separate from event-based database snapshots.

## REQ-09 barcode
Background serial COM worker; scan when PLC requests command 1. Configurable serial-only or part then serial; optional other orders/combined extraction. Automatic focus and routing to expected field. Manual entry fallback with explicit submission, same validation/mapping. Reconnect automatically, preserve validated fields for same active request, discard incomplete frames; do not accept old request data. Match recipe by part number or configurable serial digit position/length; download recipe, write configured serial/part/optional model, ACK then wait for command 2. Cancel popup and pending obsolete writes on fault or Sequence OFF. No ACK on failed or cancelled operation.

## REQ-10 display
Fluid modern web UI in standalone desktop shell, not legacy HMI aesthetic. Header client logo left, test rig name center, company logo right, current date/time. Top horizontal toolbar, no bottom menu or Start/Stop. Download, Test Config, Tag Config, Faults, Diagnostics, Reports, TDMS Viewer, User Management as permitted; admin backup/events; screen dropdown, PLC health and Exit on right. Three screens Main, Trend, Digital. Main: center/left mimics and indicators, right results, large status above bottom details, separate blinking interlock indicator, bottom serial/repeat/trial/model/rig operating time/cycle time; operator and shift visible. Idle yellow, run green with step description from XLS/CSV, fault red with fault text. No interlock displays --; active ID maps to text and blinks. Trend time X axis, multiple configurable telegram plots with enable/disable and persistent settings. Digital exactly 5 x 5, name/alias, value, unit; configure tag/min/max/alias and persist. Display limits are advisory, not safety controls. Screen switches do not stop engines.

## REQ-11 tags
Separate tabs Telegram (read address/area and decoding), System Setup (MISC real, integer/indices, Boolean, fault min/max/enable/delay arrays), Calibration (linear M/C, quadratic A/B/C, absolute/invert arrays), Report (single/array read), Fault (signed ID array), Recipe (single/array writes), PC ACK/Write (fault Boolean, command ACK, timestamp, serial, part, optional model). XLS configuration persisted. System Setup external software owns values in shared file/database; calibration external XLS owns coefficients; recipe source configurable. Tag mapping defines addresses/types/counts, not values. Validate source and address before writes.

## REQ-12 popups
Excel-driven triggers by popup ID or step number. Configurable titles, static/blinking text, local image or video (auto/loop options), multiple live telegram values, custom buttons with optional address/type/value per action (OK/Reject may use distinct addresses). No automatic ACK for informational popups. Acknowledgement button sends write but never closes instruction popup. Close only when associated trigger changes, any fault occurs or sequence OFF. New valid trigger may open another. Barcode popup also closes on fault/off (and completion); fault window exception. Fault priority; cancel obsolete pending actions; no delayed ACK after cancellation. Missing media visible as error; do not freeze engines. No arbitrary addresses from untrusted config.

## REQ-13 Test Configuration
Regular and critical enable, independent sample intervals, max file size, independent post-trigger seconds/minutes, output paths. Barcode COM port, baud/parity/data/stop bits, framing, timeout/retry. Barcode Configuration icon opens mapping editor with serial extraction/part number to recipe. Engineering provisions: PLC settings, display refresh, shift times, external paths, database settings, diagnostics thresholds. Save validated configuration atomically; version changes and defer unsafe changes until idle.

## REQ-14 Diagnostics
Separate read-only window. Overview and per-engine details; all PLC read/write data, addresses, types, raw/decoded values, current telegram, database read/write parameters/results (mask secrets), current operation and tracking ID, configured/actual period, execution time min/max/avg, jitter, counts, overruns, queues, errors, abnormality and heartbeat. TDMS buffer/file/sample metrics, COM status, database rollover/health, system CPU/RAM/disk/network. Pause display only. Export diagnostic summary, bounded history, no additional PLC polling.

## REQ-15 startup/shutdown
Configuration validation, database/auth initialization, login, engines startup and dashboard. Connection failures visible and reconnect. Proposed restrict normal exit during active sequence, controlled stop of workers and flush, no machine stop write. Independent backend can survive GUI failure. Single instance per PLC ownership.

## REQ-16 reports
Top Reports icon opens separate viewer. Right search panel year/month; select by model -> model list -> available dates -> serial list -> repeat list -> Display; or search by serial -> repeats -> Display. Left/top general data serial/model/part/repeat/trial/unique/operator/shift/test start/end/duration; report data below, table/graph or customer template later. Query Master Log and all referenced GP schemas. Export Excel and PDF; final report template deferred. Missing model supported.

## REQ-17 recipe interface
Configurable source DB/file, profile list, ID/name/version, typed single/array data, validate lengths and limits, active revision/download history. External editing interface subject to site source agreement. No fixed profile shape.

## REQ-18 TDMS viewer
Select year, date, serial/repeat and associated TDMS; selectable channels/all, start sample/count/all or time range, table with timestamps or graph, zoom/pan/cursors, Excel and Notepad-compatible TXT export; CSV additional. Read chunks and merge regular segments via manifest. Critical archive association when known. Excel row-limit handling; export full selected resolution independent of graph decimation.

## REQ-19 handshake/recovery
Write response, readback and PLC consumption confirmation where supported. Configurable multiple read/write/ACK retries, timeout/backoff. Check consumption before resending if PLC resets ACK. Request ID recommended; persistent idempotency and outbox. Reconnect revalidate active request; no stale write; no duplicate commit. PLC reset ownership, addresses and request identity require site contract.

## REQ-20 database backup
Transactions, indexes, connection pool, reconnect, durable pending events, schema registry, verified scheduled/manual backups, restore authorization, retention, disk alerts. No automatic deletion of production records.

## REQ-21 security
Salted password hash, role/permission checks backend, least privilege DB accounts, protected credentials, localhost-bound authenticated IPC/API, validated configs and PLC write allowlist, single owner, audit and session protection. No secrets in source/logs.

## REQ-22 system events
Structured bounded events, severity/time/engine/operation/request ID/test context; communication, database, logging, download, popup response, user/config audit and errors. Separate machine faults. Rate-limit repetitive diagnostics; preserve critical audit.

## REQ-23 performance
Independent scheduling/queues, bounded cache/history/buffers, backpressure explicit, CPU/RAM/disk/network and timing monitoring, watchdogs, no silent sample loss, no UI freezing. Proposed 50ms PLC, 100ms display, 250ms normal UI response, 168h endurance; measured site qualification, no hard real-time guarantee.

## REQ-24 deployment
Standalone Windows EXE with modern embedded local web UI, offline assets, splash/icon, stable installation path, proper installer/update/uninstall; data/config separated from application binaries. Proposed Python/FastAPI/PySide6 frontend and native Rust core via local gRPC; Python DB/TDMS workers initially. No browser launch required.

## REQ-25 verification
Unit, integration, simulator, hardware, GUI, fault injection, security, data integrity, performance, endurance and installer tests; evidence and traceability to all REQ IDs. Actual hardware qualification required before deployment.

## Open site inputs (do not block simulator)
PLC model/frame/address map, data layouts and word order, exact handshakes/request identity/reset, external source schemas, trial/unique/timestamp definitions, fault/interlock no-ID mapping, shift rules, rig mimic/result tags, report template, final sample/channel counts and limits. No software or hardware tests completed by documentation alone.

## REQ-26 universal modular platform and database portability
Use reusable engine and widget interfaces with versioned project profiles. Current rig is one configuration, not hardcoded platform behavior. Support selectable MySQL or Microsoft SQL Server for deployment; SQLite for standalone simulator tests. All production database semantics (Master Log, repeat allocation, report snapshot, year/size rollover and backup) must be equivalent across MySQL and MSSQL. See UNIVERSAL_PLATFORM.md. No hardware-specific source changes for supported configuration changes.
