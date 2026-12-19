"""Native offline backup and restore manager; local Windows file permissions apply."""
import sys
import os
from datetime import datetime
from time import monotonic
from pathlib import Path
from PySide6.QtCore import QThread, Signal, Slot, Qt, QTimer
from .security.native_instance import InstanceGate, foreground, request_local
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QVBoxLayout,
    QHBoxLayout, QFormLayout, QLabel, QLineEdit, QPushButton, QComboBox,
    QTabWidget, QWidget, QPlainTextEdit, QMessageBox, QProgressBar)
from .deployment import create_backup, verify_backup, restore_backup
from .app_icons import qt_icon,set_windows_identity

class Job(QThread):
    message=Signal(str)
    outcome=Signal(object)
    def __init__(self,action,parent):
        super().__init__(parent);self.action=action
    def run(self):
        last=0.0
        def progress(message):
            nonlocal last
            if self.isInterruptionRequested():raise InterruptedError("Cancelled by user; incomplete output discarded")
            now=monotonic()
            if now-last>=.25:
                self.message.emit(message);last=now
        try:self.outcome.emit((True,self.action(progress)))
        except Exception as exc:
            self.outcome.emit((False,"Cancelled by user; incomplete output discarded" if self.isInterruptionRequested() else str(exc)))

class Manager(QDialog):
    def __init__(self,root):
        super().__init__()
        self.root=Path(root);self.job=None;self.verified=None
        self._on_job_success=None
        self._close_requested=False
        self.setWindowIcon(qt_icon(root,"backup"))
        self.setWindowTitle("Dashboard | Backup & Restore Manager")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint,True)
        self.resize(780,630)
        self.setStyleSheet("QDialog {background:#edf2f6;color:#20364b} QLabel {color:#20364b} QLineEdit,QComboBox,QPlainTextEdit {background:white;color:#20364b;border:1px solid #aebfce;border-radius:4px;padding:6px} QPushButton {padding:7px 14px;border:1px solid #9cb0c2;border-radius:4px;background:white;color:#20364b} QPushButton:disabled {color:#9aa6b0} QPushButton#primary {background:#155b94;color:white;font-weight:600} QTabBar::tab {padding:10px 24px}")
        outer=QVBoxLayout(self)
        heading=QLabel("<h2>Production deployment backup</h2><p>Dynaspede · Offline project migration and recovery</p>")
        outer.addWidget(heading)
        note=QLabel("Complete backups require an offline project. Finish the test safely, exit Dashboard and close the viewers before creating a backup. Existing projects are never overwritten.")
        note.setWordWrap(True);outer.addWidget(note)
        self.tabs=QTabWidget();outer.addWidget(self.tabs)
        default=Path(os.getenv("DASHBOARD_DATA",str(Path.home()/".dashboard-sim")))
        profile=os.getenv("DASHBOARD_PROFILE","seal-press-demo")
        backup=QWidget();form=QFormLayout(backup)
        self.source=self.path_row(form,"Project folder",str(default/profile),"folder")
        self.mode=QComboBox()
        for label,value in (("Complete production deployment","complete"),("Configuration only","configuration"),("Database only","database")):self.mode.addItem(label,value)
        form.addRow("Backup type",self.mode)
        self.dest=self.path_row(form,"Backup ZIP",str(Path.home()/("Dashboard_Backup_"+datetime.now().strftime("%Y%m%d_%H%M%S")+".zip")),"save")
        self.extra=self.path_row(form,"Additional Excel/files (optional)","","folder")
        self.remote=self.path_row(form,"Native DB backup folder (remote only)","","folder")
        tip=QLabel("Linked Excel/CSV/JSON and popup media are collected automatically. For MySQL/MS SQL, first obtain a native backup of the master and all performance databases; select its folder here. Credentials and the plaintext initial password are not exported.")
        tip.setWordWrap(True);form.addRow(tip)
        self.create=QPushButton("Create and verify backup");self.create.setObjectName("primary");form.addRow(self.create)
        self.create.clicked.connect(self.create_archive)
        self.tabs.addTab(backup,"Create backup")
        restore=QWidget();form=QFormLayout(restore)
        self.archive=self.path_row(form,"Backup ZIP","","open")
        self.target=self.path_row(form,"New project data root",str(default),"folder")
        tip=QLabel("Restore creates a new project folder. It verifies each checksum, remaps linked files and disables real PLC communication. Database-only packages are extracted separately for offline recovery. Remote database files must be restored by the DBA before launching.")
        tip.setWordWrap(True);form.addRow(tip)
        buttons=QHBoxLayout();self.verify=QPushButton("Verify / review archive");self.restore=QPushButton("Restore to new project");self.restore.setObjectName("primary");self.restore.setEnabled(False)
        buttons.addWidget(self.verify);buttons.addWidget(self.restore);form.addRow(buttons)
        self.verify.clicked.connect(self.verify_archive);self.restore.clicked.connect(self.restore_archive)
        self.archive.textChanged.connect(self.invalidate)
        self.tabs.addTab(restore,"Restore")
        self.status=QLabel("Ready");outer.addWidget(self.status)
        self.progress=QProgressBar();self.progress.setRange(0,1);self.progress.setValue(0);outer.addWidget(self.progress)
        self.log=QPlainTextEdit();self.log.setReadOnly(True);self.log.document().setMaximumBlockCount(400);outer.addWidget(self.log,1)
        footer=QHBoxLayout()
        self.return_dashboard=QPushButton("Return to Dashboard");self.return_dashboard.clicked.connect(self.activate_dashboard);footer.addWidget(self.return_dashboard)
        self.cancel=QPushButton("Cancel operation");self.cancel.setEnabled(False)
        self.cancel.clicked.connect(self.cancel_job);footer.addWidget(self.cancel)
        self.close_button=QPushButton("Close");self.close_button.clicked.connect(self.close);footer.addWidget(self.close_button)
        outer.addLayout(footer)
    def path_row(self,form,label,default,kind):
        row=QHBoxLayout();edit=QLineEdit(default);row.addWidget(edit,1);button=QPushButton("Browse…");row.addWidget(button)
        def browse():
            # Qt dialog avoids blocked Windows Explorer shell extensions.
            opts=QFileDialog.Option.DontUseNativeDialog
            if kind=="folder":value=QFileDialog.getExistingDirectory(self,label,edit.text() or str(Path.home()),opts|QFileDialog.Option.ShowDirsOnly)
            elif kind=="save":value,_=QFileDialog.getSaveFileName(self,label,edit.text(),"ZIP archive (*.zip)",options=opts)
            else:value,_=QFileDialog.getOpenFileName(self,label,edit.text(),"ZIP archive (*.zip)",options=opts)
            if value:edit.setText(value)
        button.clicked.connect(browse);form.addRow(label,row);return edit
    def invalidate(self):
        self.verified=None;self.restore.setEnabled(False)
    def start(self,label,action,on_success):
        if self.job:return
        self._close_requested=False
        self.tabs.setEnabled(False);self.log.clear();self.status.setText(label);self.progress.setRange(0,0)
        self.cancel.setEnabled(True);self.close_button.setEnabled(True);self.return_dashboard.setEnabled(False)
        # QDialog.done(int) is a Qt virtual method. Never assign a job callback
        # to self.done: reject(), Escape, and the title-bar X call that method.
        job=Job(action,self);self.job=job;self._on_job_success=on_success
        job.message.connect(self.show_progress,Qt.ConnectionType.QueuedConnection)
        job.outcome.connect(self.job_outcome)
        job.finished.connect(self.job_finished)
        job.start()
    @Slot(str)
    def show_progress(self,message):
        self.status.setText(message if len(message)<=110 else message[:55]+"…"+message[-52:])
        self.status.setToolTip(message);self.log.appendPlainText(message)
    @Slot()
    def cancel_job(self):
        if self.job:
            self.job.requestInterruption();self.cancel.setEnabled(False)
            self.status.setText("Cancelling safely…")
    @Slot(object)
    def job_outcome(self,result):
        ok,value=result
        self.status.setText("Completed" if ok else ("Cancelled — partial output removed" if str(value).startswith("Cancelled by user") else "Failed — no completed archive or project was published"))
        self.progress.setRange(0,1);self.progress.setValue(int(ok))
        callback=self._on_job_success
        self._on_job_success=None
        if ok:
            try:
                if callback is not None:callback(value)
            except Exception as exc:
                # The completed operation remains valid even if its summary
                # cannot be rendered. Never strand the close controls.
                self.log.appendPlainText("Operation completed; summary display failed: "+str(exc))
        else:
            # A modal message used to block Close and job_finished. Keep errors
            # in the visible log, leaving the manager available for retry/exit.
            self.log.appendPlainText(str(value))
            if str(value).startswith("Project is in use."):
                self.status.setText("Project is open — exit Dashboard safely, then retry")
            elif not str(value).startswith("Cancelled by user"):
                self.status.setText("Failed — see details below")
    @Slot()
    def job_finished(self):
        job=self.job;self.job=None;self.tabs.setEnabled(True);self.cancel.setEnabled(False);self.close_button.setEnabled(True);self.return_dashboard.setEnabled(True)
        self._on_job_success=None
        if job:job.deleteLater()
        if self._close_requested:
            self._close_requested=False
            self.close()
    def activate_dashboard(self):
        if self.job:return
        # Activation only: never remotely stop a test or disconnect a PLC.
        project=Path(self.source.text()).resolve()
        identity=os.path.normcase(str(project))
        self.showMinimized()
        reply=request_local(identity,"dashboard",{"op":"activate"},500)
        if not reply or not reply.get("ok"):
            self.showNormal()
            self.status.setText("Dashboard not found — close any open viewers, or retry backup.")
        else:
            self.status.setText("Exit Dashboard when safe, then restore this manager from the taskbar.")
    def describe(self,m):
        size=sum(x["size"] for x in m["files"].values())
        return f"Profile: {m['profile']}\nBackup type: {m['mode']}\nDatabase: {m['backend']}\nFiles: {len(m['files'])}\nUncompressed size: {size/1048576:,.1f} MB\nLinked files: {len(m['references'])}\nCreated (UTC): {m['created_utc']}"
    def create_archive(self):
        if not self.source.text().strip() or not self.dest.text().strip():return QMessageBox.warning(self,"Missing location","Select project and backup ZIP.")
        source,dest,mode=self.source.text(),self.dest.text(),self.mode.currentData()
        extra,remote=self.extra.text().strip() or None,self.remote.text().strip() or None
        self.start("Creating backup…",lambda progress:create_backup(source,dest,mode,self.root,extra_folder=extra,server_backup=remote,progress=progress),
                   lambda m:self.log.appendPlainText("VERIFIED BACKUP\n"+self.describe(m)+"\nSaved: "+dest))
    def verify_archive(self):
        path=self.archive.text().strip()
        if not path:return QMessageBox.warning(self,"Missing archive","Select a ZIP backup.")
        self.invalidate()
        def done(m):
            self.verified=path;self.restore.setEnabled(True);self.log.appendPlainText("CHECKSUMS VERIFIED\n"+self.describe(m))
        self.start("Verifying archive…",lambda progress:verify_backup(path,progress),done)
    def restore_archive(self):
        path=self.archive.text().strip();target=self.target.text().strip()
        if not path or path!=self.verified or not target:return
        if QMessageBox.question(self,"Confirm offline restore","Create a NEW project at the selected root? Existing project data will not be overwritten. Real PLC communication will be disabled.",QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        def done(result):
            folder,m=result;self.log.appendPlainText("RESTORE VERIFIED\n"+self.describe(m)+"\nRestored: "+str(folder)+"\nSet DASHBOARD_DATA to the selected data root before launching. Review commissioning/plc-connection.original.json. Remote DB restore and credentials are manual.")
        self.start("Restoring…",lambda progress:restore_backup(path,target,progress),done)
    def _cancel_and_close(self):
        self._close_requested=True
        self.cancel_job()
        self.status.setText("Closing — waiting for safe backup cleanup…")
        self.close_button.setEnabled(False)
    def reject(self):
        if self.job:
            self._cancel_and_close();return
        super().reject()
    def closeEvent(self,event):
        if self.job:
            self._cancel_and_close();event.ignore();return
        super().closeEvent(event)

def run(root):
    from .security.demo_license import demo_mode
    if QApplication.instance() is None:set_windows_identity("backup",demo_mode(root))
    qt=QApplication.instance() or QApplication([sys.argv[0]])
    qt.setWindowIcon(qt_icon(root,"backup"))
    qt.setApplicationName("Dashboard Backup & Restore")
    # One manager per Windows user, regardless of selected project.
    window=None
    def handle(message):
        if message.get("op")=="activate":
            QTimer.singleShot(0,lambda:foreground(window))
            return {"ok":True}
        return {"ok":False}
    gate=InstanceGate("deployment-manager","backup-restore",handle)
    mutex=None;kernel=None
    try:
        if not gate.enter():return 0
        if os.name=="nt":
            import ctypes
            kernel=ctypes.WinDLL("kernel32",use_last_error=True)
            kernel.CreateMutexW.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_wchar_p]
            kernel.CreateMutexW.restype=ctypes.c_void_p
            kernel.CloseHandle.argtypes=[ctypes.c_void_p]
            mutex=kernel.CreateMutexW(None,0,"Local\\Dynaspede_backup_restore")
            if not mutex or ctypes.get_last_error()==183:raise RuntimeError("Backup manager already running")
        window=Manager(root)
        window.show()
        QTimer.singleShot(0,lambda:foreground(window))
        return qt.exec()
    except Exception as exc:
        QMessageBox.critical(None,"Backup & Restore",str(exc));return 1
    finally:
        if mutex and kernel:kernel.CloseHandle(mutex)
        gate.close()
