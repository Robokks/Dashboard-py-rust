"""Native host for independent applications. Does not import desktop.app."""
import argparse
import socket
import sys
import threading
import time
from pathlib import Path

import uvicorn
from PySide6.QtCore import QUrl
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QMenu
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from .service import APPS, ROOT, create_app

class LocalPage(QWebEnginePage):
    def __init__(self,profile,view,port):
        super().__init__(profile,view)
        self.port=port
    def acceptNavigationRequest(self,url,kind,main):
        return url.toString()=="about:blank" or (url.scheme()=="http" and url.host()=="127.0.0.1" and url.port()==self.port)

class Window(QWebEngineView):
    def __init__(self,port,title):
        super().__init__()
        self.browser=QWebEngineProfile(self) # off-the-record, separate cookies
        self.setPage(LocalPage(self.browser,self,port))
        self.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows,False)
        self.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls,False)
        self.page().windowCloseRequested.connect(self.close)
        self.browser.downloadRequested.connect(self.save_export)
        self.setWindowTitle(title)
        self.load(QUrl(f"http://127.0.0.1:{port}/"))
    def save_export(self,request):
        name,_=QFileDialog.getSaveFileName(self,"Save export",request.suggestedFileName())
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

def main(kind=None):
    if kind is None:
        parser=argparse.ArgumentParser()
        parser.add_argument("application",choices=APPS)
        kind=parser.parse_args().application
    title=APPS[kind][0]
    qt=QApplication([sys.argv[0]])
    qt.setApplicationName(title)
    qt.setOrganizationName("Dynaspede")
    qt.setWindowIcon(QIcon(str(ROOT/"frontend/dashboard-icon.svg")))
    sock=socket.socket()
    worker=server=None
    try:
        sock.bind(("127.0.0.1",0));sock.listen(128)
        port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(create_app(kind),log_level="warning",access_log=False))
        worker=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True)
        worker.start()
        deadline=time.monotonic()+15
        while not server.started and worker.is_alive() and time.monotonic()<deadline:
            qt.processEvents();time.sleep(.025)
        if not server.started:raise RuntimeError("Initialize the project with Dashboard and verify data settings.")
        window=Window(port,title)
        window.showMaximized()
        return qt.exec()
    except Exception as exc:
        QMessageBox.critical(None,title,str(exc))
        return 1
    finally:
        if server:server.should_exit=True
        if worker:worker.join(timeout=10)
        sock.close()

if __name__=="__main__":sys.exit(main())
