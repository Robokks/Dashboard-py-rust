"""Independent download-only updater; never starts Dashboard or its PLC runtime."""
import os
import sys
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox
from desktop.app_icons import set_windows_identity, qt_icon
from desktop.ota_ui import UpdateDialog

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))

def main():
    set_windows_identity("software_updater")
    app = QApplication(sys.argv)
    app.setApplicationName("Dashboard Software Updater")
    app.setWindowIcon(qt_icon(ROOT, "setup"))
    self_test = "--self-test" in sys.argv
    if (ROOT / "config/demo-license-public.pem").exists():
        if not self_test:
            QMessageBox.warning(None, "Software updater", "Production updates are not available for the demo edition.")
        return 0 if self_test else 1
    handle = None
    if os.name == "nt":
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        kernel.CreateMutexW.restype = ctypes.c_void_p
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.CloseHandle.restype = ctypes.c_int
        handle = kernel.CreateMutexW(None, False, "Local\\Dynaspede_software_updater")
        if not handle or ctypes.get_last_error() == 183:
            if handle:
                kernel.CloseHandle(handle)
            if not self_test:
                QMessageBox.warning(None, "Software updater", "Updater already running or unavailable.")
            return 1
    try:
        dialog = UpdateDialog(None)
        dialog.setWindowIcon(app.windowIcon())
        if self_test:
            if not dialog.close_button.isEnabled() or not dialog.check_button.isEnabled() or dialog.cancel_button.isEnabled():
                return 1
            QTimer.singleShot(0, dialog.reject)
        dialog.exec()
        return 0
    finally:
        if handle:
            kernel.CloseHandle(handle)

if __name__ == "__main__":
    sys.exit(main())
