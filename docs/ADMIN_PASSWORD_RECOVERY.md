# Offline administrator password recovery

Use this utility when the first-start administrator password has been lost or no longer works.

1. Put the test rig in a safe idle state and close Dashboard and its related tools.
2. In the updated source repository, right-click `Reset_Admin_Password.bat` and choose **Run as administrator**. Use a trusted checkout and Python environment.
3. Enter the existing **project data folder** containing the account store. The suggested default is `%USERPROFILE%\.dashboard-sim\seal-press-demo`, unless DASHBOARD_DATA or DASHBOARD_PROFILE is set. For a custom installation, use the actual project folder. If UAC uses another Windows account, do not assume the suggested path is the correct one.
4. Check the displayed accounts.json path, type `RESET ADMIN`, then enter and confirm a new password (at least 12 characters). The password is not echoed.
5. Start Dashboard normally and sign in as `admin` using the new password. Keep the password in an approved password manager.

The tool requires an elevated Windows administrator, an existing account database and an exclusive project lock. It does not initialize projects, start the PLC, modify reports, change model configuration, or remove other users. It uses Dashboard's normal salted password hashing and account-file replacement. Reset events are recorded in the existing audit log. The original initial-admin-password.txt, if present, is left untouched but its password no longer works. No daily master password or remote recovery endpoint is introduced.

If the project is open, the tool stops without resetting. If the account store is missing or corrupt, restore an authorized backup instead; the recovery tool will not create new accounts. If the final audit entry fails after a successful password reset, the tool reports that the password changed and warns about the audit error.

This is a source-side Windows BAT utility (no installer or EXE build required).
