"""Windows desktop host for the operator application and independent tool windows."""
import sys
import os
import ctypes
import re
import socket
import threading
import time
from pathlib import Path
import uvicorn
from PySide6.QtCore import QEvent, QProcess, Qt, QUrl, QTimer, QObject, Slot, QFile, QIODevice
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QMessageBox, QWidget
from PySide6.QtWebEngineCore import QWebEngineDownloadRequest, QWebEnginePage, QWebEngineSettings, QWebEngineScript
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebChannel import QWebChannel
from desktop.app import app, ROOT
from desktop.profile import load_profile
from desktop.splash import StartupSplash


TOOL_WINDOW_SIZES = {
    "/tools/download": (720, 440),
    "/tools/settings": (960, 480),
    "/tools/barcode": (960, 640),
    "/tools/profiles": (960, 640),
    "/tools/popups": (960, 640),
}


PAGE_ZOOM_KEYS = {Qt.Key.Key_Plus, Qt.Key.Key_Equal, Qt.Key.Key_Minus,
                  Qt.Key.Key_Underscore, Qt.Key.Key_0}
PAGE_ZOOM_EVENTS = frozenset({
    QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress, QEvent.Type.Wheel,
    QEvent.Type.NativeGesture, QEvent.Type.TouchBegin, QEvent.Type.TouchUpdate,
})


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


class PopupMediaPicker(QObject):
    """Native, user-initiated file selection for the configuration window."""
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.last_folder = str(Path.home())
        self.channel = QWebChannel(self)
        self.channel.registerObject("mediaPicker", self)
        view.page().setWebChannel(self.channel)
        library = QFile(":/qtwebchannel/qwebchannel.js")
        if library.open(QIODevice.OpenModeFlag.ReadOnly):
            script = QWebEngineScript()
            script.setName("Popup media picker")
            script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            script.setRunsOnSubFrames(False)
            script.setSourceCode(bytes(library.readAll()).decode() +
                "\nif(location.origin === 'http://127.0.0.1:" + str(view.port) +
                "' && location.pathname === '/tools/popups') "
                "window.dashboardMediaPicker = new Promise(r => new QWebChannel(qt.webChannelTransport, "
                "channel => r(channel.objects.mediaPicker)));")
            view.page().scripts().insert(script)

    @Slot(str, str, result=str)
    def choose(self, kind, current):
        from desktop.popup_config import MEDIA_TYPES, media_path
        url = self.view.url()
        if ((url.scheme(), url.host(), url.port(), url.path()) !=
                ("http", "127.0.0.1", self.view.port, "/tools/popups") or kind not in MEDIA_TYPES):
            return ""
        initial = self.last_folder
        try:
            path = Path(current)
            if current and path.is_absolute():
                media_path(current, kind)
                if path.parent.is_dir():
                    initial = str(path.parent)
        except (OSError, ValueError):
            pass
        filters = " ".join("*"+ext for ext in sorted(MEDIA_TYPES[kind]))
        chosen, _ = QFileDialog.getOpenFileName(self.view, "Select "+kind, initial,
                                               kind.capitalize()+" files ("+filters+")")
        if not chosen:
            return ""
        try:
            chosen = media_path(chosen, kind)
            if not Path(chosen).is_file():
                raise ValueError("Selected file is unavailable")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self.view, "Invalid media file", str(exc))
            return ""
        self.last_folder = str(Path(chosen).parent)
        return str(Path(chosen))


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
        self.page().zoomFactorChanged.connect(self.restore_desktop_scale)
        self.loadFinished.connect(self.restore_desktop_scale)
        self.setZoomFactor(1.0)
        # The web engine delivers input to a child widget inside this window.
        QApplication.instance().installEventFilter(self)
        self.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, True)
        self.page().windowCloseRequested.connect(self.close)
        self.page().newWindowRequested.connect(self.open_tool_window)
        self.titleChanged.connect(self.setWindowTitle)
        if root is None:
            profile.downloadRequested.connect(self.save_download)
            from desktop.popup_video import PopupVideoBridge
            self.popup_video = PopupVideoBridge(self, app, ROOT / "frontend")

    def restore_desktop_scale(self):
        if self.zoomFactor() != 1.0:
            self.setZoomFactor(1.0)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind not in PAGE_ZOOM_EVENTS or not isinstance(watched, QWidget):
            return super().eventFilter(watched, event)
        if watched is not self and not self.isAncestorOf(watched):
            return super().eventFilter(watched, event)

        if kind in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            is_zoom = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier
                           and event.key() in PAGE_ZOOM_KEYS)
        elif kind == QEvent.Type.Wheel:
            is_zoom = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        elif kind == QEvent.Type.NativeGesture:
            is_zoom = event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture
        else:
            is_zoom = len(event.points()) > 1

        if is_zoom:
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def open_tool_window(self, request):
        # The request identifies the tool before the native window is shown.
        child = DesktopWindow(self.port, self.root)
        screen = self.screen() or QApplication.primaryScreen()
        bounds = screen.availableGeometry()
        width, height = TOOL_WINDOW_SIZES.get(request.requestedUrl().path(), (1180, 780))
        child.resize(min(width, max(400, bounds.width()-32)), min(height, max(300, bounds.height()-64)))
        child.move(bounds.center()-child.rect().center())
        self.root.children_windows.append(child)
        if request.requestedUrl().path() == '/tools/popups':
            child.media_picker = PopupMediaPicker(child)
        request.openIn(child.page())
        child.show()

    def closeEvent(self, event):
        if self is self.root:
            runtime=getattr(app.state,"runtime",None)
            if runtime and (runtime.telegram.get("sequence_on") or runtime.logger.status()["state"]=="recording"):
                QMessageBox.warning(self,"Test active","Finish the active test and logging before exiting.")
                event.ignore();return
            self.popup_video.clear()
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
        page = request.page()
        if page is None:
            request.cancel()
            return
        url = request.url()
        open_in_notepad = (
            os.name == "nt"
            and page.url().path() == "/tools/logs"
            and (url.scheme(), url.host(), url.port()) == ("http", "127.0.0.1", self.port)
            and re.fullmatch(r"/api/logs/[^/]+/export/txt", url.path()) is not None
            and request.mimeType().split(";", 1)[0] == "text/plain"
        )
        path, _ = QFileDialog.getSaveFileName(self, "Save export", request.suggestedFileName())
        if not path:
            request.cancel()
            return
        destination = Path(path)
        request.setDownloadDirectory(str(destination.parent))
        request.setDownloadFileName(destination.name)
        if open_in_notepad:
            request.stateChanged.connect(lambda state: self.open_notepad_export(state, destination))
        request.accept()

    def open_notepad_export(self, state, destination):
        if state != QWebEngineDownloadRequest.DownloadState.DownloadCompleted:
            return
        executable = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "notepad.exe"
        started, _ = QProcess.startDetached(str(executable), [str(destination)])
        if not started:
            QMessageBox.warning(self, "Open in Notepad", "Windows could not open the saved text file in Notepad.")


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
