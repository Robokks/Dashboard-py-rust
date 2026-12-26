"""Offline, local Windows administrator recovery. No network or PLC access."""
import ctypes
import getpass
import os
import sys
import warnings
from pathlib import Path

from .auth import Accounts, PERMISSIONS
from .audit import Audit
from .project_lock import ProjectLock
from ..configuration.data_layout import DataLayout, MARKER


def windows_admin():
    return os.name == "nt" and bool(ctypes.windll.shell32.IsUserAnAdmin())


def windows_identity():
    size = ctypes.c_ulong(256)
    name = ctypes.create_unicode_buffer(size.value)
    if not ctypes.windll.advapi32.GetUserNameW(name, ctypes.byref(size)):
        raise OSError("Unable to identify the Windows administrator")
    return "Windows:" + name.value


def project_layout(root):
    """Require an existing, unambiguous project; never initialize or migrate it."""
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Select an existing project folder")
    marker = root / MARKER
    flat = root / "accounts.json"
    organized = root / "security" / "accounts.json"
    if marker.exists():
        if marker.read_text(encoding="utf8").strip() != "1" or flat.exists():
            raise ValueError("Invalid or mixed project layout")
        layout = DataLayout(root, True)
    else:
        if organized.exists():
            raise ValueError("Organized account store has no layout marker")
        layout = DataLayout(root, False)
    if not (layout.folder("security") / "accounts.json").is_file():
        raise ValueError("No existing accounts.json in the selected project")
    if not layout.folder("audit").is_dir():
        raise ValueError("Existing audit directory is missing")
    return layout


def default_project():
    return Path(os.getenv("DASHBOARD_DATA", str(Path.home()/".dashboard-sim"))) / os.getenv(
        "DASHBOARD_PROFILE", "seal-press-demo")


def validate_password(password, confirmation):
    if password != confirmation:
        raise ValueError("Passwords do not match")
    if not 12 <= len(password) <= 256 or not password.strip():
        raise ValueError("Use a password of 12 to 256 characters")
    if password != password.strip() or any(ord(c) < 32 for c in password):
        raise ValueError("Password cannot contain control characters or surrounding spaces")


def reset_existing_admin(root, password, confirmation):
    if not windows_admin():
        raise PermissionError("Run locally as an elevated Windows administrator")
    validate_password(password, confirmation)
    layout = project_layout(root)
    lock = ProjectLock(layout.root)
    lock.acquire()
    try:
        layout = project_layout(layout.root)
        accounts = Accounts(layout.folder("security"), bootstrap=False)
        actor = windows_identity()
        audit = Audit(layout.folder("audit"))
        audit.add(actor, "admin_password_reset_requested", "Offline local recovery: admin")
        accounts.put("admin", password, "Admin", sorted(PERMISSIONS))
        try:
            audit.add(actor, "admin_password_reset_completed", "Offline local recovery: admin")
        except Exception:
            # The account update is already durable; do not imply it failed.
            return False
        return True
    finally:
        lock.close()


def main():
    try:
        if not windows_admin():
            raise PermissionError("Right-click Reset_Admin_Password.bat and choose Run as administrator")
        if len(sys.argv) != 1 or not sys.stdin.isatty() or not sys.stdout.isatty():
            raise ValueError("Use the interactive local console; password arguments are not supported")
        print("Close Dashboard and its related tools after placing the machine in a safe idle state.")
        print("Select the existing project folder, not the source/installation folder.")
        from desktop.configuration.machine_data import apply_machine_data
        if apply_machine_data():
            print("Using the configured machine-wide production data directory.")
        else:
            print("If elevation uses a different Windows account, the suggested path may be different.")
        suggested = default_project()
        entered = input(f"Project folder [{suggested}]: ").strip()
        layout = project_layout(Path(entered.strip('"')) if entered else suggested)
        print(f"Account store: {layout.folder('security') / 'accounts.json'}")
        if input("Type RESET ADMIN to confirm: ") != "RESET ADMIN":
            print("Cancelled. No account changes.")
            return 1
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("New admin password (minimum 12 characters): ")
            confirmation = getpass.getpass("Confirm new password: ")
        audited = reset_existing_admin(layout.root, password, confirmation)
        print("Admin password reset successfully. Sign in as admin using your new password.")
        print("Any old initial-admin-password.txt is no longer valid; store the new password securely.")
        if not audited:
            print("WARNING: Password changed, but the final audit entry could not be written.")
            return 2
        return 0
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        return 1
    except (OSError, RuntimeError, ValueError, getpass.GetPassWarning) as exc:
        # Do not echo arbitrary exception payloads that might contain credentials.
        if isinstance(exc, (PermissionError, ValueError, RuntimeError)) and (
            type(exc) in (PermissionError, ValueError, RuntimeError)
        ):
            # JSONDecodeError and other store errors are handled generically below.
            print("Recovery stopped:", str(exc))
        else:
            print("Recovery stopped: account store, audit file, or console unavailable.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
