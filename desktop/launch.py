"""Windows desktop host for the operator application and independent tool windows."""
import sys
import os
import ctypes
import json
from urllib.parse import parse_qs
import re
import socket
import threading
import time
from pathlib import Path
import uvicorn
from PySide6.QtCore import QProcess, Qt, QUrl, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QMessageBox
from PySide6.QtWebEngineCore import QWebEngineDownloadRequest, QWebEnginePage, QWebEngineSettings,QWebEngineScript
from desktop.native_window import FixedScaleWindow
from desktop.app import app, ROOT
from desktop.configuration.profile import load_profile
from desktop.recording.report_paths import suggested_destination
from desktop.splash import StartupSplash
from desktop.app_icons import qt_icon, set_windows_identity
from desktop.security.native_instance import InstanceGate,project_identity,foreground


def dashboard_icon():
    """Neutral seal press symbol, independent of client or company branding."""
    return qt_icon(ROOT,"dashboard")


TOOL_WINDOW_SIZES = {
    "/tools/models": (960, 700),
    "/tools/fault": (1440, 900),
    "/tools/backup": (860, 580),
    "/tools/sequence_ids": (1100, 700),
    "/tools/download": (920, 560),
    "/tools/settings": (960, 480),
    "/tools/shifts": (760, 540),
    "/tools/barcode": (960, 640),
    "/tools/profiles": (960, 640),
    "/tools/profile": (1100, 720),
    "/tools/popups": (960, 640),
}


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
        if local and is_main_frame and url.path().startswith("/desktop/open-application/"):
            if self.owner is self.owner.root:
                kind=url.path().rsplit("/",1)[-1]
                QTimer.singleShot(0,lambda:self.owner.open_external_application(kind))
            return False
        if local and is_main_frame and url.path() == "/desktop/software-update":
            if self.owner is self.owner.root and self.url().path()=="/":
                QTimer.singleShot(0,self.owner.open_software_update)
            return False
        if local and is_main_frame and url.path() == "/desktop/deployment-manager":
            if (self.owner is self.owner.root and self.url().path()=="/") or self.url().path()=="/tools/backup":
                QTimer.singleShot(0,self.owner.open_deployment_manager)
            return False
        if local and is_main_frame and url.path() == "/desktop/exit":
            QTimer.singleShot(0, self.owner.close)
            return False
        if local and is_main_frame and url.path()=="/desktop/automatic-output-browse":
            if self.url().path()=="/tools/settings":
                query=parse_qs(url.query(QUrl.ComponentFormattingOption.FullyEncoded),keep_blank_values=True)
                field=query.get("field",[""])[0];path=query.get("path",[""])[0]
                QTimer.singleShot(0,lambda:self.owner.browse_output_folder(field,path))
            return False
        if local and is_main_frame and url.path()=="/desktop/download-source-browse":
            if self.url().path()=="/tools/download":
                query=parse_qs(url.query(QUrl.ComponentFormattingOption.FullyEncoded),keep_blank_values=True)
                kind=query.get("kind",[""])[0]
                path=query.get("path",[""])[0]
                QTimer.singleShot(0,lambda:self.owner.browse_download_source(kind,path))
            return False
        if local and is_main_frame and url.path() in ("/desktop/popup-browse", "/desktop/popup-video-preview"):
            # The native command is not an HTTP endpoint and must never navigate the page.
            if self.url().path() == "/tools/popups":
                query = parse_qs(url.query(QUrl.ComponentFormattingOption.FullyEncoded), keep_blank_values=True)
                kind = query.get("kind", [""])[0]
                path = query.get("path", [""])[0]
                if url.path() == "/desktop/popup-browse":
                    QTimer.singleShot(0, lambda: self.owner.browse_popup_media(kind, path))
                else:
                    QTimer.singleShot(0, lambda: self.owner.preview_popup_video(path))
            return False
        return local


class DesktopWindow(FixedScaleWindow):
    """Shared browser profile preserves the authenticated session in tool windows."""

    def __init__(self, port, root=None, *, standalone_tools=True):
        super().__init__()
        self.port = port
        self.root = root or self
        self.standalone_tools=root.standalone_tools if root else standalone_tools
        if root is None:
            self.children_windows = []
        else:
            self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle("Dashboard")
        self.setWindowIcon(dashboard_icon())
        self.last_media_folder = str(Path.home())
        profile = root.page().profile() if root else self.page().profile()
        self.setPage(LocalPage(profile, self))
        if self.standalone_tools and root is None:
            script=QWebEngineScript();script.setName('native-dashboard');script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation);script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld);script.setSourceCode('window.dashboardNative=true;');self.page().scripts().insert(script)
        self.install_desktop_scale()
        self.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, True)
        self.page().windowCloseRequested.connect(self.close)
        self.page().newWindowRequested.connect(self.open_tool_window)
        self.titleChanged.connect(self.setWindowTitle)
        if root is None:
            profile.downloadRequested.connect(self.save_download)
            from desktop.operator.popup_video import PopupVideoBridge
            self.popup_video = PopupVideoBridge(self, app, ROOT / "frontend")

    def open_software_update(self):
        from desktop.security.demo_license import demo_mode
        runtime=getattr(app.state,"runtime",None)
        if not runtime or not runtime.native_delegation.can_update() or demo_mode(ROOT):
            QMessageBox.warning(self,"Access denied","Software update requires a production administrator.")
            return
        from desktop.ota_ui import UpdateDialog
        existing=getattr(self,"_update_dialog",None)
        if existing is not None:
            existing.showNormal();existing.raise_();existing.activateWindow()
            return
        dialog=UpdateDialog(self)
        self._update_dialog=dialog
        def closed(_result):
            self._update_dialog=None
            dialog.deleteLater()
        dialog.finished.connect(closed)
        dialog.show()

    def open_deployment_manager(self):
        runtime=getattr(app.state,"runtime",None)
        if not runtime or not runtime.native_delegation.can_launch("backup_restore"):
            QMessageBox.warning(self,"Access denied","Backup & Restore access is not available for this account.")
            return
        # Detached process owns activation; keep Dashboard non-blocking.
        # Repeated clicks while the first process starts are coalesced.
        if getattr(self.root,"_deployment_launch_pending",False):return
        self.root._deployment_launch_pending=True
        QTimer.singleShot(1500,lambda:setattr(self.root,"_deployment_launch_pending",False))
        if getattr(sys,"frozen",False):
            program,args=sys.executable,["--deployment-manager"]
        else:
            program,args=sys.executable,["-m","desktop.launch","--deployment-manager"]
        started,_=QProcess.startDetached(program,args,str(ROOT))
        if not started:
            QMessageBox.warning(self,"Backup & restore","Could not open the offline deployment manager.")
        elif self is not self.root and self.url().path()=="/tools/backup":
            self.close()

    def open_external_application(self,kind):
        names={"report_viewer":"ReportViewer","data_viewer":"DataViewer","user_manager":"UserManager"}
        runtime=getattr(app.state,"runtime",None)
        if kind not in names or not runtime or not runtime.native_delegation.can_launch(kind):
            QMessageBox.warning(self,"Access denied","Application access is not available for this account.")
            return
        if getattr(sys,"frozen",False):
            name=names[kind]
            program=Path(sys.executable).parent/name/(name+".exe")
            if not program.is_file():
                QMessageBox.warning(self,"External application","Install the matching standalone application package.")
                return
            started,_=QProcess.startDetached(str(program),[],str(program.parent))
        else:
            started,_=QProcess.startDetached(sys.executable,["-m","applications."+kind],str(ROOT))
        if not started:QMessageBox.warning(self,"External application","Could not start application.")

    def open_tool_window(self, request):
        url=request.requestedUrl()
        external={"/tools/users":"user_manager","/tools/reports":"report_viewer","/tools/logs":"data_viewer"}
        if self.standalone_tools and url.scheme()=="http" and url.host()=="127.0.0.1" and url.port()==self.port and url.path() in external:
            self.open_external_application(external[url.path()])
            return
        # The request identifies the tool before the native window is shown.
        child = DesktopWindow(self.port, self.root)
        screen = self.screen() or QApplication.primaryScreen()
        bounds = screen.availableGeometry()
        width, height = TOOL_WINDOW_SIZES.get(request.requestedUrl().path(), (1180, 780))
        child.resize(min(width, max(400, bounds.width()-32)), min(height, max(300, bounds.height()-64)))
        child.move(bounds.center()-child.rect().center())
        self.root.children_windows.append(child)
        request.openIn(child.page())
        child.show()

    def browse_output_folder(self,field,current):
        if self.url().path()!="/tools/settings" or field not in ("pdfRoot","csvRoot"):return
        initial=current if current and Path(current).is_dir() else str(Path.home())
        chosen=QFileDialog.getExistingDirectory(self,"Select report destination",initial,
            QFileDialog.Option.ShowDirsOnly|QFileDialog.Option.DontUseNativeDialog)
        if chosen:self.page().runJavaScript("document.getElementById("+json.dumps(field)+").value="+json.dumps(chosen))

    def browse_download_source(self,kind,current):
        if self.url().path()!="/tools/download" or kind not in ("calibration","setup_trip","setup","trip_limits"):return
        initial=self.last_media_folder
        try:
            p=Path(current)
            if p.is_absolute() and p.parent.is_dir():initial=str(p.parent)
        except (OSError,ValueError):pass
        file_filter="LabVIEW and configuration files (*.xls *.xlsx *.csv *.json)" if kind in ("calibration","setup") else "Combined setup (*.csv *.json *.xlsx *.dat *.dtlg);;All files (*)" if kind=="setup_trip" else "Configuration files (*.csv *.json *.xlsx)"
        chosen,_=QFileDialog.getOpenFileName(self,"Select configuration file",initial,file_filter)
        if chosen and self.url().path()=="/tools/download":
            self.last_media_folder=str(Path(chosen).parent)
            self.page().runJavaScript("window.dispatchEvent(new CustomEvent('dashboard-download-source-selected',{detail:"+json.dumps({"kind":kind,"path":chosen})+"}))")

    def browse_popup_media(self, kind, current):
        from desktop.operator.popup_config import MEDIA_TYPES, media_path
        if self.url().path() != "/tools/popups" or kind not in MEDIA_TYPES:
            return
        initial = self.last_media_folder
        try:
            if current:
                media_path(current, kind)
                p = Path(current)
                if p.is_absolute() and p.parent.is_dir():
                    initial = str(p.parent)
        except (OSError, ValueError):
            pass
        filters = " ".join("*"+ext for ext in sorted(MEDIA_TYPES[kind]))
        chosen, _ = QFileDialog.getOpenFileName(self, "Select "+kind, initial,
                                               kind.capitalize()+" files ("+filters+")")
        result = {"path": "", "error": ""}
        if chosen:
            try:
                chosen = media_path(chosen, kind)
                if not Path(chosen).is_file():
                    raise ValueError("Selected file is unavailable")
                self.last_media_folder = str(Path(chosen).parent)
                result["path"] = str(Path(chosen))
            except (OSError, ValueError) as exc:
                result["error"] = str(exc)
        if self.url().path() == "/tools/popups":
            self.page().runJavaScript("window.dispatchEvent(new CustomEvent('dashboard-media-selected',{detail:"+
                                      json.dumps(result)+"}))")

    def preview_popup_video(self, raw_path):
        """Open a local video in Qt Multimedia, independent of WebEngine codecs."""
        if self.url().path() != "/tools/popups":
            return
        from desktop.operator.popup_config import resolve_media
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        from PySide6.QtMultimediaWidgets import QVideoWidget
        from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QLabel
        try:
            path = resolve_media(raw_path, "video", app.state.runtime.data, ROOT/"frontend")
            if not path.is_file():
                raise ValueError("Video file unavailable")
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "Video preview", str(exc))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Video preview — "+path.name)
        dialog.resize(760, 460)
        layout = QVBoxLayout(dialog)
        video = QVideoWidget(dialog)
        layout.addWidget(video, 1)
        status = QLabel("Preview only — no PLC writes. Sound muted.", dialog)
        layout.addWidget(status)
        controls = QHBoxLayout()
        play, pause, stop, close = [QPushButton(x, dialog) for x in ("Play", "Pause", "Stop", "Close")]
        for button in (play, pause, stop, close):
            controls.addWidget(button)
        layout.addLayout(controls)
        player = QMediaPlayer(dialog)
        audio = QAudioOutput(dialog)
        audio.setMuted(True)
        player.setAudioOutput(audio)
        player.setVideoOutput(video)
        player.errorOccurred.connect(lambda *_: status.setText(player.errorString() or "Video could not be decoded"))
        play.clicked.connect(player.play)
        pause.clicked.connect(player.pause)
        stop.clicked.connect(player.stop)
        close.clicked.connect(dialog.accept)
        player.setSource(QUrl.fromLocalFile(str(path)))
        player.play()
        try:
            dialog.exec()
        finally:
            player.stop()
            player.setSource(QUrl())
            dialog.deleteLater()

    def closeEvent(self, event):
        if self is self.root:
            runtime=getattr(app.state,"runtime",None)
            if runtime and (runtime.telegram.get("sequence_on") or runtime.logger.status()["state"]=="recording"):
                QMessageBox.warning(self,"Test active","Finish the active test and logging before exiting.")
                event.ignore();return
            update_dialog=getattr(self,"_update_dialog",None)
            if update_dialog is not None:update_dialog.close()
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
        suggested = request.suggestedFileName()
        if page.url().path() == "/tools/reports":
            try:
                destination = suggested_destination(load_profile(ROOT)["id"], suggested)
                if destination is not None:
                    suggested = str(destination)
            except OSError as exc:
                request.cancel()
                QMessageBox.warning(self, "Report export", f"Unable to create report folder: {exc}")
                return
        path, _ = QFileDialog.getSaveFileName(self, "Save export", suggested)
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
    from desktop.security.demo_license import demo_mode
    if demo_mode(ROOT):os.environ.setdefault("DASHBOARD_DATA",str(Path.home()/".dashboard-demo"))
    if len(sys.argv)==2 and sys.argv[1]=="--deployment-manager":
        from desktop.deployment_ui import run
        return run(ROOT)
    if len(sys.argv)==3 and sys.argv[1]=="--self-test":
        from desktop.packaged_check import run
        return run(sys.argv[2])
    if sys.stdout is None or sys.stderr is None:
        log_root=Path(os.getenv("DASHBOARD_DATA",str(Path.home()/".dashboard-sim")))
        log_root.mkdir(parents=True,exist_ok=True)
        stream=(log_root/"desktop-startup.log").open("a",encoding="utf8",buffering=1)
        sys.stdout=sys.stderr=stream
    set_windows_identity("dashboard",demo_mode(ROOT))
    qt = QApplication(sys.argv)
    qt.setWindowIcon(dashboard_icon())
    from desktop.security.license_ui import prepare as prepare_license, monitor as monitor_license
    try:
        licence=prepare_license(ROOT,force="--demo-license" in sys.argv)
        if "--demo-license" in sys.argv:return 0
    except Exception as exc:
        QMessageBox.critical(None,"Demo licence",str(exc));return 1
    qt.setApplicationName("Dashboard"+(" Demo" if licence else ""))
    qt.setApplicationDisplayName("Dashboard")
    qt.setWindowIcon(dashboard_icon())
    qt.setOrganizationName("Dynaspede")
    mutex=None
    kernel=None
    gate=None
    view=None
    try:
        identity=project_identity(load_profile(ROOT)["id"])
        def handle(msg):
            if msg.get("op")=="activate":
                QTimer.singleShot(0,lambda:foreground(view));return {"ok":True}
            runtime=getattr(app.state,"runtime",None)
            broker=getattr(runtime,"native_delegation",None)
            return broker.handle(msg) if broker else {"ok":False}
        gate=InstanceGate(identity,"dashboard",handle)
        if not gate.enter():return 0
    except Exception as exc:
        if gate:gate.close()
        QMessageBox.critical(None,"Application startup failed",str(exc));return 1
    if os.name=="nt":
        kernel=ctypes.WinDLL("kernel32",use_last_error=True)
        kernel.CreateMutexW.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_wchar_p]
        kernel.CreateMutexW.restype=ctypes.c_void_p
        kernel.CloseHandle.argtypes=[ctypes.c_void_p]
        mutex=kernel.CreateMutexW(None,0,"Local\\DynaspedeDashboardSimulator")
        if not mutex or ctypes.get_last_error()==183:
            if mutex:kernel.CloseHandle(mutex)
            gate.close()
            QMessageBox.warning(None,"Dashboard already open","Another project or an older Dashboard instance is running.")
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
        splash.stage("Initializing application services…")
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
        if licence:view.setWindowTitle("Dashboard — DEMO")
        splash.close()
        licence_timer=monitor_license(qt,licence,view)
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
        if gate:gate.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
