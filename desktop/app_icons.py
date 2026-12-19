"""Offline app icon paths and separate Windows taskbar identities."""
import os
from pathlib import Path

SUFFIX={"dashboard":"","report_viewer":".ReportViewer","data_viewer":".DataViewer",
        "user_manager":".UserManager","backup":".BackupRestore","virtual_plc":".VirtualPLC","software_updater":".SoftwareUpdater"}

def app_id(kind,demo=False):
    return ("Dynaspede.DashboardDemo" if demo else "Dynaspede.Dashboard")+SUFFIX[kind]

def set_windows_identity(kind,demo=False):
    if os.name!="nt":return
    import ctypes
    # Assign before creating any native windows; do not group source launches under Python.
    shell=ctypes.WinDLL("shell32",use_last_error=True)
    set_id=shell.SetCurrentProcessExplicitAppUserModelID
    set_id.argtypes=[ctypes.c_wchar_p];set_id.restype=ctypes.c_long
    set_id(app_id(kind,demo))

def icon_path(root,kind):
    return Path(root)/"frontend"/"icons"/(kind+".ico")

def qt_icon(root,kind):
    from PySide6.QtGui import QIcon
    return QIcon(str(icon_path(root,kind)))
