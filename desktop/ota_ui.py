"""Nonblocking update check/download; installation remains a deliberate offline action."""
from PySide6.QtCore import QThread, Signal, Qt
from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QPushButton, QProgressBar
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from .ota import CURRENT_VERSION, check, download

class Worker(QThread):
    result = Signal(object)
    error = Signal(str)
    progress = Signal(int)
    def __init__(self, action, parent):
        super().__init__(parent)
        self.action = action
    def run(self):
        try:
            self.result.emit(self.action(lambda n, total: self.progress.emit(int(n * 100 / total))))
        except Exception as exc:
            self.error.emit(str(exc))

class UpdateDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Dashboard — Software update")
        self.resize(530, 250)
        self.job = None
        self.release = None
        self.path = None
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Installed version: " + CURRENT_VERSION))
        self.status = QLabel("Check GitHub for a qualified Windows installer.")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        layout.addWidget(self.bar)
        self.check_button = QPushButton("Check for updates")
        self.download_button = QPushButton("Download verified installer")
        self.folder_button = QPushButton("Open download folder")
        for button in (self.check_button, self.download_button, self.folder_button):
            layout.addWidget(button)
        self.download_button.setEnabled(False)
        self.folder_button.setEnabled(False)
        self.check_button.clicked.connect(self.start_check)
        self.download_button.clicked.connect(self.start_download)
        self.folder_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.path.parent))))
    def start(self, action, callback):
        if self.job:
            return
        self.check_button.setEnabled(False)
        self.download_button.setEnabled(False)
        self.job = Worker(action, self)
        self.job.result.connect(callback)
        self.job.error.connect(self.status.setText)
        self.job.progress.connect(self.bar.setValue)
        self.job.finished.connect(self.finished)
        self.job.start()
    def finished(self):
        self.job.deleteLater()
        self.job = None
        self.check_button.setEnabled(True)
        self.download_button.setEnabled(self.release is not None)
    def start_check(self):
        self.release = None
        self.status.setText("Checking GitHub…")
        self.start(lambda progress: check(), self.checked)
    def checked(self, release):
        self.release = release
        self.status.setText("Available: " + release["tag"] if release else "No newer stable version available.")
    def start_download(self):
        if self.release:
            self.bar.setValue(0)
            self.status.setText("Downloading directly from GitHub…")
            self.start(lambda progress: download(self.release, progress), self.downloaded)
    def downloaded(self, path):
        self.path = path
        self.folder_button.setEnabled(True)
        self.status.setText("SHA-256 verified. Finish the test safely, exit Dashboard and all viewers, then run Dashboard-Setup.exe from the download folder.")
    def reject(self):
        if not self.job:
            super().reject()
    def closeEvent(self, event):
        if self.job:
            event.ignore()
        else:
            super().closeEvent(event)
