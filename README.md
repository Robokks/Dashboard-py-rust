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

Existing installations keep their current data layout. New organized roots can be selected explicitly with `DASHBOARD_DATA_LAYOUT=auto`. The application installation directory is separate from operational project data.

## Running updated Python source on Windows

Use the same interpreter for installing requirements and launching the Dashboard:

```bat
python -m pip install -r desktop\requirements.txt
python -m desktop.launch
```

If using a virtual environment, replace both occurrences of `python` with its `Scripts\python.exe`. Installing a new Python dependency does not require rebuilding the Rust runtime. Normal production startup does not load the demo cryptography module; a demo build requires it and fails closed if it is missing.

## Shared production data for multiple Windows users

Close Dashboard and its viewers before backing up and copying the existing
production data to an authorized shared folder. Set the machine-level variables
once in elevated PowerShell (replace the example path with the verified data
root, not the individual project folder):

```powershell
[Environment]::SetEnvironmentVariable("DASHBOARD_DATA", "D:\Testing Modules\DashboardData", "Machine")
[Environment]::SetEnvironmentVariable("DASHBOARD_PROFILE", "seal-press-demo", "Machine")
```

Grant appropriate Modify permissions to the authorized Windows users on the
shared folder. The Dashboard, Report Viewer, Data Viewer and User Manager read
these machine settings directly before startup, overriding stale per-user data
and profile settings. If the configured project is missing or inaccessible,
startup stops rather than creating an empty user-local project. No automatic
copy, migration or PLC configuration change is performed. Demo and isolated
packaged self-test retain their separate data roots. Without a machine setting,
development behavior is unchanged.

## Local Windows EXE build and installation

From the repository root, double-click `Build_Install_Dashboard.bat`.
Build prerequisites: Python 3.12 x64, Rust x64 Windows MSVC toolchain
(with its C++ build tools), and Inno Setup 6.

The BAT calls `Build_EXE.bat installer`, builds the complete application bundle
and opens the installer wizard. First-time production installations default to
`D:\Testing Modules\Dashboard`; choose Browse to install elsewhere.
Upgrades suggest the previous installation location, but the destination page
remains available. Close all application and viewer windows before installing.

The complete build contains Dashboard, Report Viewer, Data Viewer, User Manager,
Software Updater, the Rust core, frontend, configuration and runtime dependencies.
The installer is saved as `dist\installer\Dashboard-Setup.exe`.
For a build without installation, use `Build_EXE.bat` or
`Build_EXE.bat installer` to create the setup EXE only.
Existing operational data and the configured data directory are not relocated.
Installation does not request administrator privileges, but the destination
must be writable by the current Windows user. Local builds are not
release-qualified.


## PLC-connected barcode scanner (optional)

In **Barcode config**, enable barcode scanning and choose **PLC scanner (D registers)**.
Set the PLC barcode start address, string capacity in bytes, and the input byte
order. For example only, D6000 with a 30-byte capacity reads 15 D words.
Low-byte-first input uses word 0x3231 for the characters "12"; high-byte-first
uses 0x3132. Confirm the actual address and encoding with the PLC program.
The existing PC COM-port scanner remains the default source.

When command 1 arrives, the barcode popup reads the configured PLC buffer.
The PLC must hold a complete ASCII barcode until the request is acknowledged.
PLC mode uses serial-only capture and combined timestamp/master registration.
The existing model, variant, program and adapter matching workflow is reused.
In **Tag config → PLC write**, map the existing `serial_swapped` STRING
binding with enough capacity for the serial, underscore and repeat number.
The existing master log allocates the repeat; for serial 1234 and repeat 2,
the logical output is `1234_2`, with the existing swapped word encoding
(0x3132, 0x3334, 0x5F32). No separate repeat-number write is needed.
The PC sends the existing ACK only after the registration and verified writes.
Invalid or empty input is shown in the popup and Barcode Scanner diagnostics.

PLC scanner input is independent of the PC COM port. When a machine is operated
entirely without the PC, the PLC remains responsible for its own barcode and
sequence behavior. The PC cannot allocate repeat numbers, create master logs,
or return ACKs while it is offline; this feature does not add offline recovery
or change PLC bypass or machine safety logic.

## LH and RH home feedback

The press mimic shows LH Home and RH Home, each with independent Servo Home
and Program Home lamps. In **Tag config → Digital inputs (DI)**, use these
four tag names (Boolean, count 1):

- `LH SERVO HOME`
- `LH PROGRAM HOME`
- `RH SERVO HOME`
- `RH PROGRAM HOME`

Use the actual PLC address (or local bit index in the configured DI array).
There are no default production addresses; existing Servo Home mappings remain
valid. The dashboard reads the active DI map, so the lamps remain visible even
when a tag is not yet mapped, and reflect saved mapping changes on subsequent
I/O polls. Unmapped or invalid input is not treated as OFF; disconnected feedback
is shown as red dashes. These are indication-only signals.
