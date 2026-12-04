# Independent applications (development)
Run from repository root with the same DASHBOARD_DATA and DASHBOARD_PROFILE as Dashboard:
- python -m applications.user_manager
- python -m applications.report_viewer
- python -m applications.data_viewer

Each has its own loopback server, login, browser profile and process. No PLC runtime import or PLC API routes. Dashboard native toolbar opens these processes; browser-based Dashboard legacy tool routes remain for existing automation and browser testing. Independent apps require login even when launched from Dashboard; single sign-on is deliberately not implemented until a secure one-time handoff is qualified. Existing project must be initialized first. User Manager permits account changes only with the Dashboard project lock available, protecting active machine operation. Report Viewer opens a read-only repository per request; Data Viewer reads completed TDMS manifests only. Remote read-only database credentials must be provisioned by IT. The UI reuses existing screens; dedicated application branding and GUI screenshot qualification remain development work. No EXE or OTA packaging.