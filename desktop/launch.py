"""Local webview desktop shell; simulator only."""
import sys,socket,threading,time
import uvicorn
from PySide6.QtWidgets import QApplication
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtCore import QUrl
from desktop.app import app
def main():
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(128);port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,log_level="warning"))
    worker=threading.Thread(target=lambda:server.run(sockets=[sock]));worker.start()
    try:
        end=time.monotonic()+15
        while not server.started and worker.is_alive() and time.monotonic()<end:time.sleep(.05)
        if not server.started:raise RuntimeError("Backend unavailable")
        qt=QApplication(sys.argv);view=QWebEngineView();view.setWindowTitle("Dynaspede | Simulator");view.resize(1440,900)
        view.load(QUrl(f"http://127.0.0.1:{port}/"));view.show();qt.exec()
    finally:server.should_exit=True;worker.join()
if __name__=="__main__":main()
