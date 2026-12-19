# Dashboard source organization
The Python implementations are grouped by responsibility. The old top-level module files are import-only compatibility aliases (not duplicate implementations); old tests, scripts and imports remain usable.

| Package | Responsibility |
|---|---|
| desktop/plc/ | analog_acquisition, digital_acquisition, io_diagnostics, plc_blocks, plc_engineering, plc_transactions, real_slmp, sim_plc, slmp, transport, virtual_slmp, tag_editor, tag_workbook |
| desktop/configuration/ | settings, profile, display_config, download_sources, recipe_profiles |
| desktop/operator/ | barcode, workflow, fault_catalog, popup_config, popup_video, popup_workbook |
| desktop/security/ | auth, audit, project_lock |
| desktop/diagnostics/ | probes, resources |
| desktop/recording/ | logging_engine, logger_journal, log_recovery, viewers |
| desktop/storage/ | store |
| desktop/logger_shared/ | Reusable journal, recorder and export primitives |
| desktop/app.py | Runtime orchestration and HTTP API |
| desktop/launch.py | Native Windows/Qt application entry point |
| frontend/ | Shared GUI and dashboard; frontend/tools/ contains feature windows |
| core/ | Rust engine and gRPC protocol |
| config/profiles/ | Versioned project defaults |
| virtual_plc/ | Independent virtual PLC simulator |
| tests/ and qa/ | Unit/integration, GUI and endurance verification |
| packaging/ | Deferred installer and application packaging |
| docs/ | Requirements, designs and commissioning guides |

New backend work belongs in the appropriate package; use canonical imports for new modules. Keep legacy aliases until external callers are migrated. This change does not change PLC tag addresses, network protocol, or GUI routes.
