# Operational data folders (development)
The selected project lives under the configured data root (DASHBOARD_DATA) / project ID. No live files are moved or copied automatically. Old projects remain flat; a new organized project is marked by .data-layout-v1 and must never be opened as flat data. Existing flat projects cannot be switched to organized mode in-place; a supervised migration with backup is separate work.

Example development root on Windows (no installation or EXE build):
```bat
set "DASHBOARD_DATA=D:\Dynaspede\DashboardData"
set "DASHBOARD_DATA_LAYOUT=auto"
python -m desktop.launch
```

```
DashboardData/
  seal-press-demo/
    .data-layout-v1
    .project.lock
    configuration/
      settings.json             # recipes, barcode, logging, popup catalog; single authoritative store
      plc/                      # PLC connection, active/draft maps, I/O diagnostics
      display/                  # trend/digital configuration
      faults/                   # fault catalog
      downloads/                # download-sources.csv and legacy JSON fallback
    security/                   # accounts and initial admin credential file
    audit/                      # audit journal
    database/                   # SQLite master and performance shards (remote SQL stays remote)
    logs/
      regular/YYYY/YYYY-MM-DD/test-id/
      critical/YYYY/YYYY-MM-DD/test-id/
    backups/
    media/                      # user-managed popup images/videos
    inputs/
      calibration/
      system_setup/
      profiles/                 # import/export files, not a second recipe database
    reports/                    # optional user export destination
    diagnostics/                # reserved for project diagnostic files
```

Existing configured absolute input paths remain unchanged. Inputs, reports and diagnostics directories are provided as organizational destinations; native save dialogs still allow an authorized user to choose other locations. Startup log remains at the data-root level. For normal development without a machine setting, the source default data root remains the current home-directory path. On Windows production native launches, an administrator-set machine-level DASHBOARD_DATA takes precedence over per-user and inherited process values. The machine DASHBOARD_PROFILE (or seal-press-demo if unset) selects an existing shared project. See the README for setup. No data is automatically moved or created if the shared project is missing. Setting DASHBOARD_DATA with no mode retains legacy behavior for new explicit roots (or reopens an already marked organized project). Set DASHBOARD_DATA_LAYOUT=auto to select layout based on existing data, or organized to require a fresh/marked organized root. Nothing in this change implements OTA, embedded resources, the D-only installer or EXE packaging.

The Model Selection window stores model names, allowed drive program numbers, optional PLC-write preference and the last local selection in the project settings folder as `model-catalog.json`. It is included in configuration/complete backups. Existing projects need no migration; the catalog starts empty.

Model match uses the existing barcode master serial_start/serial_length; unique extracted keys select a model. Operators save one drive-program label per model. When enabled, matched model_no and drive_program_no are written as REAL32 via configured PCWrite bindings and read back before barcode ACK. Missing/ambiguous matches or unselected programs block barcode writes. The catalog starts disabled for backward compatibility; no PLC address is assumed.
