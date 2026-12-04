# PLC and Configuration Interface Specification
All addresses, data sizes and source paths are site supplied; simulator values must be clearly labelled.

## PLC blocks
| Tab | Direction | Blocks |
|---|---|---|
| Telegram | continuous read | configured address ranges and decoded tag layout |
| Fault | continuous read | signed integer array; -1 inactive |
| Report | continuous read | typed single values or arrays |
| Recipe | event write | arbitrary typed single values and arrays |
| System Setup | event write | MISC real/integer/Boolean, fault min/max/enable/delay arrays |
| Calibration | event write | linear M/C, quadratic A/B/C, absolute/invert arrays |
| PC ACK/Write | event write | serial, part, optional model, timestamp, command ACK, separate Boolean fault ACK |

Tag fields: stable ID/name, block, device/address or DB/offset, type, single/array, element count, string length/encoding, byte/word order, enabled, source key, unit/scale/offset where appropriate. Telegram fields also semantic roles for sequence/bench/mode/heartbeat/step/interlock/popup/PC command/time. Fault signed type must represent -1. SLMP frame format and address bounds checked against actual model. S7 layout and access mode must be configured with PLC engineer. No hardcoded production addresses.
Calibration source XLS columns: stable PLC channel index, M, linear C, A, B, polynomial C, absolute, invert; convert columns to arrays in PLC index order, not visual sorting. System Setup shared file/DB source values mapped by stable key/index. Recipe source typed arrays/scalars; explicit revision. Reject duplicate indices, missing entries, nonfinite numbers, overflow, type mismatch, wrong lengths, unapproved destinations. Optional identifiers disabled rather than writing stale content; enabled missing field is validation error unless explicitly permitted by contract.

## Handshake
Command 1 barcode; 2 timestamp; 6 snapshot. ACK block separate integer; ACK 6 confirmed; ACK 1/2 proposed. Fault ACK separate Boolean. Recommended request ID, echoed ACK ID, consumption feedback, error code, reset owner; specify trigger conditions and timings with PLC. Readback can use same configured address or dedicated PLC echo; check consumption first if reset fast. Retry defaults 3 read/write, 5 ACK, 100ms interval, 2s confirmation timeout, 1s communication timeout, 2s reconnect; configurable and bench tested. No acknowledgement before DB commit and required writes. Request reset/change must be observed; same command without identity cannot safely disambiguate after restart.

## Workbook contracts (proposed names, legacy XLS supported)
PLC_Tags.xls: sheets Telegram, SystemSetup, Calibration, Report, Fault, Recipe, PCWrite; columns above.
Fault_Master.xls/CSV: FaultID, FaultName, Cause, Remedies.
Step_Master.xls/CSV: StepNumber, Description.
Interlock_Master.xls/CSV: InterlockID, Description; no-interlock sentinel site defined.
Popup_Master.xls: Popups (ID, TriggerType, TriggerValue, Title, Enabled); Content (ID, Order, Type, TextOrPath, Blink, interval, font/color, autoplay/loop/audio); Parameters (ID, tag key, alias, unit, limits, order); Buttons (ID, label, write enabled, approved destination tag/address, type, value, order). No close-on-response field. Local media only; validate file locations and allowed actions.

Use **Popup config → Import file** while the sequence and logging are idle. The desktop
accepts XLS, XLSX or a CSV file from **Download CSV template**. The import replaces the
active project's popup catalog. Edit and reimport the file to apply later changes.
An absolute media path points to a file on this PC. A relative media path starts in
the active project's data folder. The simulator validates button writes against its
permitted destinations and keeps each instruction open until its trigger changes,
a fault occurs or the sequence ends.

Barcode map: scanning order, required field, framing/validation pattern, digit extraction start/length, exact part/serial key, profile ID/revision; ambiguous matches rejected; test sample option. Serial-only and part-then-serial confirmed, other orders optional.
Test config: independent regular/critical intervals, max file bytes, post-trigger seconds, enabled, output folder; critical retention 3600s; COM options, PLC/network, external paths, shift times, GUI/diagnostics and database settings. Save/load atomically. Configuration examples are non-production.
