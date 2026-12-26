"""Native host for independent applications. Does not import desktop.app."""
import argparse
import os
import ctypes
import socket
import sys
import threading
import time
from pathlib import Path

import uvicorn
from PySide6.QtCore import QUrl,QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QMenu
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings,QWebEngineHttpRequest
from desktop.native_window import FixedScaleWindow
from desktop.app_icons import qt_icon,set_windows_identity
from .service import APPS, ROOT, create_app
from desktop.configuration.profile import load_profile
from desktop.configuration.machine_data import apply_machine_data
from desktop.recording.report_paths import suggested_destination
from desktop.security.native_instance import InstanceGate,project_identity,request_local,foreground
from desktop.security.native_sessions import ViewerDelegation

class LocalPage(QWebEnginePage):
    def __init__(self,profile,view,port):
        super().__init__(profile,view)
        self.port=port
    def acceptNavigationRequest(self,url,kind,main):
        return url.toString()=="about:blank" or (url.scheme()=="http" and url.host()=="127.0.0.1" and url.port()==self.port)

class Window(FixedScaleWindow):
    def __init__(self,port,title,kind=None):
        super().__init__()
        self.browser=QWebEngineProfile(self) # off-the-record, separate cookies
        self.setPage(LocalPage(self.browser,self,port))
        self.install_desktop_scale()
        self.setWindowIcon(qt_icon(ROOT,kind or next((k for k,v in APPS.items() if title in (k,v[0])),"dashboard")))
        self.setMinimumSize(900,560)
        self.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows,False)
        self.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls,False)
        self.page().windowCloseRequested.connect(self.close)
        self.browser.downloadRequested.connect(self.save_export)
        self.setWindowTitle(title)
        self.port=port
        self.handoff_in_progress=False
        self.loadFinished.connect(self._handoff_finished)
    def _handoff_finished(self,ok):
        if not self.handoff_in_progress:return
        self.handoff_in_progress=False
        # Recover to the viewer or manual login instead of showing raw API JSON.
        if self.url().path()=="/api/native-login":
            self.load(QUrl(f"http://127.0.0.1:{self.port}/"))
    def open_session(self,delegation):
        if self.handoff_in_progress:return
        self.handoff_in_progress=True
        ticket=delegation.prepare()
        if ticket:
            request=QWebEngineHttpRequest(QUrl(f"http://127.0.0.1:{self.port}/api/native-login"))
            request.setMethod(QWebEngineHttpRequest.Method.Post)
            request.setHeader(b"X-Native-Login",ticket.encode())
            self.load(request)
        else:self.load(QUrl(f"http://127.0.0.1:{self.port}/"))
    def save_export(self,request):
        suggested=request.suggestedFileName()
        if self.url().path()=="/tools/reports":
            try:
                destination=suggested_destination(load_profile(ROOT)["id"],suggested)
                if destination is not None:suggested=str(destination)
            except OSError as exc:
                request.cancel()
                QMessageBox.warning(self,"Report export",f"Unable to create report folder: {exc}")
                return
        name,_=QFileDialog.getSaveFileName(self,"Save export",suggested)
        if not name:request.cancel();return
        path=Path(name)
        request.setDownloadDirectory(str(path.parent))
        request.setDownloadFileName(path.name)
        request.accept()
    def contextMenuEvent(self,event):
        menu=QMenu(self)
        for action in (QWebEnginePage.WebAction.Undo,QWebEnginePage.WebAction.Redo,QWebEnginePage.WebAction.Cut,QWebEnginePage.WebAction.Copy,QWebEnginePage.WebAction.Paste,QWebEnginePage.WebAction.SelectAll):
            item=self.page().action(action)
            if item.isEnabled():menu.addAction(item)
        if not menu.isEmpty():menu.exec(event.globalPos())

def activate_existing(window,delegation):
    foreground(window)
    if window is not None and window.url().path()=="/login" and not delegation.blocked:
        window.open_session(delegation)

def main(kind=None):
    from desktop.security.demo_license import demo_mode
    if demo_mode(ROOT):os.environ.setdefault("DASHBOARD_DATA",str(Path.home()/".dashboard-demo"))
    else:
        try:
            apply_machine_data()
        except (OSError, ValueError, RuntimeError) as exc:
            qt=QApplication.instance() or QApplication([sys.argv[0]])
            QMessageBox.critical(None,"Shared data configuration",str(exc))
            return 1
    if kind is None:
        parser=argparse.ArgumentParser()
        parser.add_argument("application",choices=APPS)
        kind=parser.parse_args().application
    title=APPS[kind][0]
    if sys.stdout is None or sys.stderr is None:
        folder=Path(os.getenv("DASHBOARD_DATA",str(Path.home()/".dashboard-sim")))
        folder.mkdir(parents=True,exist_ok=True)
        stream=(folder/(kind+"-startup.log")).open("a",encoding="utf8",buffering=1)
        sys.stdout=sys.stderr=stream
    set_windows_identity(kind,demo_mode(ROOT))
    qt=QApplication([sys.argv[0]])
    qt.setWindowIcon(qt_icon(ROOT,kind))
    from desktop.security.license_ui import prepare as prepare_license, monitor as monitor_license
    try:licence=prepare_license(ROOT)
    except Exception as exc:
        QMessageBox.critical(None,"Demo licence",str(exc));return 1
    qt.setApplicationName(title)
    qt.setOrganizationName("Dynaspede")
    sock=socket.socket()
    worker=server=None
    gate=None;window=None;delegation=None;mutex=None;kernel=None
    try:
        identity=project_identity(load_profile(ROOT)["id"])
        delegation=ViewerDelegation(kind,lambda msg:request_local(identity,"dashboard",msg))
        def activate():
            activate_existing(window,delegation)
        def handle(msg):
            if msg.get("op")=="activate":
                QTimer.singleShot(0,activate)
                return {"ok":True}
            return {"ok":False}
        gate=InstanceGate(identity,kind,handle)
        if not gate.enter():return 0
        if os.name=="nt":
            # Keep installer upgrades from replacing any running viewer.
            kernel=ctypes.WinDLL("kernel32",use_last_error=True)
            kernel.CreateMutexW.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_wchar_p]
            kernel.CreateMutexW.restype=ctypes.c_void_p
            kernel.CloseHandle.argtypes=[ctypes.c_void_p]
            mutex=kernel.CreateMutexW(None,0,"Local\\Dynaspede_"+kind)
            if not mutex or ctypes.get_last_error()==183:raise RuntimeError("Another project or application instance is already open")
        sock.bind(("127.0.0.1",0));sock.listen(128)
        port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(create_app(kind,delegation),log_level="warning",access_log=False))
        worker=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True)
        worker.start()
        deadline=time.monotonic()+15
        while not server.started and worker.is_alive() and time.monotonic()<deadline:
            qt.processEvents();time.sleep(.025)
        if not server.started:raise RuntimeError("Initialize the project with Dashboard and verify data settings.")
        window=Window(port,title,kind)
        window.open_session(delegation)
        window.showMaximized()
        licence_timer=monitor_license(qt,licence,window)
        return qt.exec()
    except Exception as exc:
        QMessageBox.critical(None,title,str(exc))
        return 1
    finally:
        if server:server.should_exit=True
        if worker:worker.join(timeout=10)
        sock.close()
        if delegation:delegation.sign_out()
        if mutex and kernel:kernel.CloseHandle(mutex)
        if gate:gate.close()

if __name__=="__main__":sys.exit(main())
