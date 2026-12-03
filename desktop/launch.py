"""Windows desktop host for the operator application and independent tool windows."""
import sys
import os
import ctypes
import socket
import threading
import time
from pathlib import Path
import uvicorn
from PySide6.QtCore import Qt, QUrl, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QMessageBox
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from desktop.app import app, ROOT
from desktop.profile import load_profile
from desktop.splash import StartupSplash


class LocalPage(QWebEnginePage):
    """Keep every native window inside the application's local HTTP origin."""

    def __init__(self, profile, owner):
        super().__init__(profile, owner)
        self.owner = owner

    def javaScriptConfirm(self, security_origin, message):
        # Do not expose the browser origin in operator-facing confirmations.
        return QMessageBox.question(self.owner, "Dashboard — Confirmation", message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def javaScriptAlert(self, security_origin, message):
        QMessageBox.information(self.owner, "Dashboard — Information", message)

    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):
        if url.toString() == "about:blank":
            return True
        local = (
            url.scheme() == "http"
            and url.host() == "127.0.0.1"
            and url.port() == self.owner.port
        )
        if local and is_main_frame and url.path() == "/desktop/exit":
            QTimer.singleShot(0, self.owner.close)
            return False
        return local


class DesktopWindow(QWebEngineView):
    """Shared browser profile preserves the authenticated session in tool windows."""

    def __init__(self, port, root=None):
        super().__init__()
        self.port = port
        self.root = root or self
        if root is None:
            self.children_windows = []
        else:
            self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle("Dashboard")
        profile = root.page().profile() if root else self.page().profile()
        self.setPage(LocalPage(profile, self))
        self.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, True)
        self.page().windowCloseRequested.connect(self.close)
        self.titleChanged.connect(self.setWindowTitle)
        if root is None:
            profile.downloadRequested.connect(self.save_download)

    def createWindow(self, window_type):
        # Tool navigation runs in a real top-level desktop window, not an operator tab.
        child = DesktopWindow(self.port, self.root)
        screen = self.screen() or QApplication.primaryScreen()
        bounds = screen.availableGeometry()
        child.resize(min(1180, max(400, bounds.width()-32)), min(780, max(300, bounds.height()-64)))
        child.move(bounds.center()-child.rect().center())
        self.root.children_windows.append(child)
        child.show()
        return child

    def closeEvent(self, event):
        if self is self.root:
            runtime=getattr(app.state,"runtime",None)
            if runtime and (runtime.telegram.get("sequence_on") or runtime.logger.status()["state"]=="recording"):
                QMessageBox.warning(self,"Test active","Finish the active test and logging before exiting.")
                event.ignore();return
            for child in list(self.children_windows):
                child.close()
        elif self in self.root.children_windows:
            self.root.children_windows.remove(self)
        super().closeEvent(event)

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        for action in (
            QWebEnginePage.WebAction.Undo, QWebEnginePage.WebAction.Redo,
            QWebEnginePage.WebAction.Cut, QWebEnginePage.WebAction.Copy,
            QWebEnginePage.WebAction.Paste, QWebEnginePage.WebAction.SelectAll,
        ):
            item = self.pageAction(action)
            if item.isEnabled():
                menu.addAction(item)
        if menu.actions():
            menu.exec(event.globalPos())

    def save_download(self, request):
        if request.page() is None:
            request.cancel()
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save export", request.suggestedFileName())
        if not path:
            request.cancel()
            return
        destination = Path(path)
        request.setDownloadDirectory(str(destination.parent))
        request.setDownloadFileName(destination.name)
        request.accept()


def main():
    if len(sys.argv)==3 and sys.argv[1]=="--self-test":
        from desktop.packaged_check import run
        return run(sys.argv[2])
    if sys.stdout is None or sys.stderr is None:
        log_root=Path(os.getenv("DASHBOARD_DATA",str(Path.home()/".dashboard-sim")))
        log_root.mkdir(parents=True,exist_ok=True)
        stream=(log_root/"desktop-startup.log").open("a",encoding="utf8",buffering=1)
        sys.stdout=sys.stderr=stream
    qt = QApplication(sys.argv)
    qt.setApplicationName("Dashboard")
    qt.setApplicationDisplayName("Dashboard")
    qt.setOrganizationName("Dynaspede")
    mutex=None
    kernel=None
    if os.name=="nt":
        kernel=ctypes.WinDLL("kernel32",use_last_error=True)
        kernel.CreateMutexW.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_wchar_p]
        kernel.CreateMutexW.restype=ctypes.c_void_p
        kernel.CloseHandle.argtypes=[ctypes.c_void_p]
        mutex=kernel.CreateMutexW(None,0,"Local\\DynaspedeDashboardSimulator")
        if not mutex or ctypes.get_last_error()==183:
            if mutex:kernel.CloseHandle(mutex)
            QMessageBox.warning(None,"Dashboard already open","Close the running dashboard before opening another instance.")
            return 1
    splash = None
    server = None
    worker = None
    sock = None
    view = None
    try:
        profile = load_profile(ROOT)
        splash = StartupSplash(profile["title"])
        splash.begin()
        splash.stage("Initializing simulator and local services…")
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        sock.listen(128)
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        worker = threading.Thread(target=lambda: server.run(sockets=[sock]))
        worker.start()
        deadline = time.monotonic() + 15
        while not server.started and worker.is_alive() and time.monotonic() < deadline:
            qt.processEvents()
            time.sleep(.025)
        if not server.started:
            raise RuntimeError("Backend unavailable")
        splash.stage("Opening operator login…")
        view = DesktopWindow(port)
        bounds = (view.screen() or qt.primaryScreen()).availableGeometry()
        view.resize(min(1440, bounds.width()), min(900, bounds.height()))
        load_result = []
        view.loadFinished.connect(lambda ok: load_result.append(ok))
        view.load(QUrl(f"http://127.0.0.1:{port}/"))
        deadline = time.monotonic() + 20
        while not load_result and time.monotonic() < deadline:
            qt.processEvents()
            time.sleep(.025)
        if not load_result or not load_result[-1]:
            raise RuntimeError("Login page unavailable")
        # Keep the startup reveal visible briefly, but never fake service readiness.
        splash.stage("Ready — opening operator station…")
        while not splash.minimum_elapsed():
            qt.processEvents()
            time.sleep(.016)
        view.showMaximized()
        splash.close()
        qt.exec()
    except Exception as exc:
        if splash:
            splash.close()
        QMessageBox.critical(None, "Application startup failed", str(exc))
        return 1
    finally:
        if server:
            server.should_exit = True
        if worker:
            worker.join()
        if sock:
            sock.close()
        if mutex and kernel:kernel.CloseHandle(mutex)
    return 0


if __name__ == "__main__":
    sys.exit(main())
