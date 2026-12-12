# Windows offline demo licensing
Production builds remain unchanged. A demo distribution is built with config/demo-license-public.pem containing the issuer PUBLIC PEM; distribute separately from production, with an independent installation folder. The default demo project data root is .dashboard-demo. The demo supports only the internal simulator and SQLite. Backup & Restore stays available after expiration.

## Issuer setup
On the authorized development PC install requirements and generate an encrypted signing key outside the repository:
    python -m desktop.security.demo_issuer init D:\Issuer\dashboard.private.pem D:\Issuer\dashboard.public.pem
Keep the private PEM and passphrase offline. Do not upload them to GitHub or customer PCs.
In GitHub repository Settings > Secrets and variables > Actions > Variables, create DASHBOARD_DEMO_PUBLIC_KEY containing the PUBLIC PEM only. Run the Windows package workflow with package_exe and demo_edition selected. It builds Dashboard-Demo-Setup.exe into a separate installation directory and Start menu group. The normal package does not contain the demo policy. For a local source-only demo, copy ONLY the public PEM to config/demo-license-public.pem (ignored by Git).

The first demo launch shows the PC device ID. Issue a signed key:
    python -m desktop.security.demo_issuer issue D:\Issuer\dashboard.private.pem --device DEVICE_ID --days 30
Paste the D1 key in the activation dialog. Use Dashboard.exe --demo-license to renew. Demo duration is selected by the issuer; default 30 days.

The signed key includes absolute UTC expiration and PC identity. DPAPI-protected file and registry state outside project backups retain the highest observed UTC time. Monotonic runtime checks detect rollback/frozen time (2 second tolerance). A forward jump past expiry stays expired. The native app checks every 5 seconds and closes on invalid state; real PLC and remote DB are blocked in this edition.

Offline licensing cannot guarantee trusted time across arbitrary reboots, VM snapshots, local admin modification, or deletion of all protected state. Restrict system time privileges and use a non-admin demo account. Stronger guarantees need trusted online time or hardware-backed time. No private key has been provisioned automatically.
