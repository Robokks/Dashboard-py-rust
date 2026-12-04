# Dashboard Py-Rust

Configuration-driven industrial PLC supervisory desktop dashboard. Python/web UI with a native Rust core, MySQL / Microsoft SQL Server traceability and TDMS logging. Primary protocol Mitsubishi SLMP; Siemens S7 adapter provision.

## Version 1.0 planning baseline

- [Universal modular platform and database options](docs/UNIVERSAL_PLATFORM.md)
- [Implementation status](docs/IMPLEMENTATION_STATUS.md)

- [Software requirements specification](docs/SRS.md)
- [Software design and architecture](docs/SDD.md)
- [PLC and external configuration interfaces](docs/INTERFACES.md)
- [Database and logging design](docs/DATA_DESIGN.md)
- [Modern dashboard UI/UX specification](docs/UI_UX.md)
- [Development and verification plan](docs/DEVELOPMENT_TEST_PLAN.md)

Simulator prototype source is committed; production qualification has not started. Site-specific addresses, credentials, customer assets and production data must not be committed. Engineering defaults are design proposals, not verified hardware settings.

## Development folder structure

- [Source packages and responsibilities](docs/SOURCE_LAYOUT.md)
- [Operational project data layout](docs/DATA_FOLDER_STRUCTURE.md)

Existing installations keep their current data layout. New organized roots can be selected explicitly with `DASHBOARD_DATA_LAYOUT=auto`. Packaging, installation changes and OTA are deferred.
