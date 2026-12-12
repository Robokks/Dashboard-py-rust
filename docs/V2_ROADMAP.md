# Dashboard V2 development
Production baseline: main at 1967dee67fa43047c7c55913780e500b883d318a, QA #209 passed. The current installer reports 0.9.0; V2 is a separate development line (2.0.0-dev), not a released version. Never merge or deploy V2 to production without explicit approval.

## Isolation
Use a separate Git clone or worktree and run run_v2_development.bat on development/v2. It selects a separate LOCALAPPDATA data root, local SQLite, and simulator-only startup. Do not copy production configuration into it without reviewing paths and disabling automatic outputs. The current production installer workflow is main-only. V2 packaging is deliberately not yet enabled; a future V2 installer must have a distinct AppId, directory, shortcuts and data root. No shared-data concurrent use.

## Scope and staged acceptance
| Stage | Features | State |
|---|---|---|
| 1 | Disk space monitoring, engine watchdog, communication statistics, disk/database health | Initial disk warnings, system network rates and advisory engine liveness added; PLC per-transaction statistics, stall detection and DB checks pending |
| 2 | Scheduled backup, archive compression, crash recovery | Pending. Verified snapshots; idle-only, pause/cancel, atomic archive publication; no permanent deletion by default. Existing offline backup and log journal recovery retained |
| 3 | Configuration change history, PLC configuration comparison, configuration version rollback | Pending. Typed allowlist, exact old/new values, operator audit, validation and preview; never silently write PLC or roll back DB |
| 4 | Diagnostic bundle export, machine identity | Pending. Redacted bounded bundle, no credentials, identity/branding configurable |
| 5 | Software update manager, licence management | Pending. Signed packages, rollback, explicit offline activation, safe demo/production separation; no automatic installation during a running machine |
| 6 | Remote monitoring | Pending. Read-only, authenticated, encrypted access via private network; no remote PLC writes, no exposure of production dashboard API |
| 7 | Qualification | Pending. Windows simulator functional, native GUI, fault injection, endurance, upgrade/restore, security and separate installer validation. Real PLC acceptance requires physical rig access |

Stage 1 additions are observational only; no watchdog-triggered restart or machine-control action. Disk thresholds are advisory defaults (warning <=15% or <=5 GiB, critical <=5% or <=1 GiB). Network rates are whole-system bytes/s, not PLC bandwidth. Database status is last reported error, not an integrity check. No claims of completed QA until workflow results are inspected.
