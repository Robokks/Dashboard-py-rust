"""Responsive, cancellable Qt-network update dialog; never auto-execute installers."""
import json
from PySide6.QtCore import QTimer, Qt, QUrl
from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QPushButton,QProgressBar
from PySide6.QtGui import QDesktopServices
from PySide6.QtNetwork import QNetworkAccessManager,QNetworkRequest,QNetworkReply
from .ota import (CURRENT_VERSION,API,RELEASES_PAGE,MAX_RELEASE_RESPONSE,
                  CHECK_TIMEOUT_MS,DOWNLOAD_IDLE_TIMEOUT_MS,select_release,VerifiedDownload)

class UpdateDialog(QDialog):
    def __init__(self,parent):
        super().__init__(parent)
        self.setWindowTitle("Dashboard — Software update")
        self.resize(560,320)
        self.reply=None
        self.kind=None
        self.release=None
        self.path=None
        self.transfer=None
        self.metadata=bytearray()
        self.manager=QNetworkAccessManager(self)
        self.manager.setRedirectPolicy(QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy)
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.timed_out)
        layout=QVBoxLayout(self)
        layout.addWidget(QLabel("Installed version: "+CURRENT_VERSION))
        self.status=QLabel("Check GitHub for a qualified Windows installer.")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.bar=QProgressBar()
        self.bar.setRange(0,100)
        layout.addWidget(self.bar)
        self.check_button=QPushButton("Check for updates")
        self.download_button=QPushButton("Download verified installer")
        self.folder_button=QPushButton("Open download folder")
        self.releases_button=QPushButton("Open GitHub releases")
        self.cancel_button=QPushButton("Cancel")
        self.close_button=QPushButton("Close")
        for button in (self.check_button,self.download_button,self.folder_button,self.releases_button,self.cancel_button,self.close_button):
            layout.addWidget(button)
        self.check_button.clicked.connect(self.start_check)
        self.download_button.clicked.connect(self.start_download)
        self.folder_button.clicked.connect(self.open_folder)
        self.releases_button.clicked.connect(lambda:QDesktopServices.openUrl(QUrl(RELEASES_PAGE)))
        self.cancel_button.clicked.connect(self.cancel)
        self.close_button.clicked.connect(self.reject)
        self.refresh_buttons()

    def refresh_buttons(self):
        busy=self.reply is not None
        self.check_button.setEnabled(not busy)
        self.download_button.setEnabled(not busy and self.release is not None)
        self.folder_button.setEnabled(self.path is not None)
        self.cancel_button.setEnabled(busy)
        self.close_button.setEnabled(True)

    def open_folder(self):
        if self.path is not None:QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.path.parent)))

    def start(self,url,kind,timeout):
        request=QNetworkRequest(QUrl(url))
        request.setRawHeader(b"User-Agent",b"Dynaspede-Dashboard")
        if kind=="check":request.setRawHeader(b"Accept",b"application/vnd.github+json")
        self.kind=kind
        reply=self.manager.get(request)
        self.reply=reply
        reply.setReadBufferSize(1024*1024)
        reply.readyRead.connect(lambda:self.consume(reply))
        reply.finished.connect(lambda:self.finished(reply))
        self.timer.start(timeout)
        self.refresh_buttons()

    def start_check(self):
        if self.reply is not None:return
        self.release=None
        self.metadata.clear()
        self.bar.setRange(0,0)
        self.status.setText("Checking GitHub… (15 second timeout)")
        try:self.start(API,"check",CHECK_TIMEOUT_MS)
        except Exception as exc:self.stop("Update check failed: "+str(exc))

    def start_download(self):
        if self.reply is not None or self.release is None:return
        try:
            self.transfer=VerifiedDownload(self.release)
            self.bar.setRange(0,100)
            self.bar.setValue(0)
            self.status.setText("Downloading directly from GitHub…")
            self.start(self.transfer.url,"download",DOWNLOAD_IDLE_TIMEOUT_MS)
        except Exception as exc:self.stop("Download failed: "+str(exc))

    def consume(self,reply):
        if self.reply is not reply:return
        try:
            data=bytes(reply.readAll())
            if not data:return
            if self.kind=="check":
                if len(self.metadata)+len(data)>MAX_RELEASE_RESPONSE:raise ValueError("Release response too large")
                self.metadata.extend(data)
            else:
                self.transfer.write(data)
                self.bar.setValue(int(self.transfer.size*100/self.transfer.total))
                self.timer.start(DOWNLOAD_IDLE_TIMEOUT_MS)
        except Exception as exc:self.stop("Update failed: "+str(exc))

    def finished(self,reply):
        if self.reply is not reply:return
        if reply.error()!=QNetworkReply.NetworkError.NoError:
            status=reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            detail=reply.errorString()
            if status in (401,403,404,429):
                detail=f"GitHub HTTP {status}. Check repository access, proxy/firewall or API rate limit."
            self.stop("Update request failed: "+detail)
            return
        self.consume(reply)
        if self.reply is not reply:return
        try:
            if self.kind=="check":
                self.release=select_release(json.loads(self.metadata))
                message="Available: "+self.release["tag"] if self.release else "No newer stable version available."
                self.stop(message)
            else:
                self.path=self.transfer.finish()
                self.transfer=None
                self.stop("SHA-256 verified. Finish the test safely, exit Dashboard and all viewers, then run Dashboard-Setup.exe from the download folder.",complete=True)
        except Exception as exc:self.stop("Update failed: "+str(exc))

    def stop(self,message,complete=False):
        # Detach before abort: abort may emit finished synchronously.
        reply,self.reply=self.reply,None
        self.kind=None
        self.timer.stop()
        if reply is not None:
            if not reply.isFinished():reply.abort()
            reply.deleteLater()
        if self.transfer is not None:
            try:self.transfer.cancel()
            except OSError as exc:message+="; partial file cleanup failed: "+str(exc)
            self.transfer=None
        self.metadata.clear()
        self.status.setText(message)
        self.bar.setRange(0,100)
        self.bar.setValue(100 if complete else 0)
        self.refresh_buttons()

    def timed_out(self):
        if self.reply is not None:
            self.stop("GitHub check timed out. Check internet/proxy access and retry." if self.kind=="check"
                      else "Download timed out (no data for 30 seconds). Retry when connected.")

    def cancel(self):
        if self.reply is not None:self.stop("Update cancelled. No installer was executed.")

    def reject(self):
        self.cancel()
        super().reject()

    def closeEvent(self,event):
        self.cancel()
        super().closeEvent(event)
