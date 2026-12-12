"""Native offline backup and restore manager; local Windows file permissions apply."""
import sys
import os
from datetime import datetime
from pathlib import Path
from PySide6.QtCore import QThread, Signal, Slot
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QVBoxLayout,
    QHBoxLayout, QFormLayout, QLabel, QLineEdit, QPushButton, QComboBox,
    QTabWidget, QWidget, QPlainTextEdit, QMessageBox, QProgressBar)
from .deployment import create_backup, verify_backup, restore_backup

class Job(QThread):
    message=Signal(str)
    outcome=Signal(object)
    def __init__(self,action,parent):
        super().__init__(parent);self.action=action
    def run(self):
        try:self.outcome.emit((True,self.action(self.message.emit)))
        except Exception as exc:self.outcome.emit((False,str(exc)))

class Manager(QDialog):
    def __init__(self,root):
        super().__init__()
        self.root=Path(root);self.job=None;self.verified=None
        self.setWindowTitle("Dashboard | Backup & Restore Manager")
        self.resize(780,630)
        self.setStyleSheet("QDialog {background:#edf2f6;color:#20364b} QLabel {color:#20364b} QLineEdit,QComboBox,QPlainTextEdit {background:white;color:#20364b;border:1px solid #aebfce;border-radius:4px;padding:6px} QPushButton {padding:7px 14px;border:1px solid #9cb0c2;border-radius:4px;background:white;color:#20364b} QPushButton:disabled {color:#9aa6b0} QPushButton#primary {background:#155b94;color:white;font-weight:600} QTabBar::tab {padding:10px 24px}")
        outer=QVBoxLayout(self)
        heading=QLabel("<h2>Production deployment backup</h2><p>Dynaspede · Offline project migration and recovery</p>")
        outer.addWidget(heading)
        note=QLabel("Close Dashboard, Report Viewer, Data Viewer and User Manager before taking or restoring a backup. Disconnect production PLC communication before commissioning. Existing projects are never overwritten.")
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
        close=QPushButton("Close");close.clicked.connect(self.close);outer.addWidget(close)
    def path_row(self,form,label,default,kind):
        row=QHBoxLayout();edit=QLineEdit(default);row.addWidget(edit,1);button=QPushButton("Browse…");row.addWidget(button)
        def browse():
            if kind=="folder":value=QFileDialog.getExistingDirectory(self,label,edit.text() or str(Path.home()))
            elif kind=="save":value,_=QFileDialog.getSaveFileName(self,label,edit.text(),"ZIP archive (*.zip)")
            else:value,_=QFileDialog.getOpenFileName(self,label,edit.text(),"ZIP archive (*.zip)")
            if value:edit.setText(value)
        button.clicked.connect(browse);form.addRow(label,row);return edit
    def invalidate(self):
        self.verified=None;self.restore.setEnabled(False)
    def start(self,label,action,done):
        if self.job:return
        self.tabs.setEnabled(False);self.log.clear();self.status.setText(label);self.progress.setRange(0,0)
        job=Job(action,self);self.job=job;self.done=done
        job.message.connect(self.log.appendPlainText)
        job.outcome.connect(self.job_outcome)
        job.finished.connect(self.job_finished)
        job.start()
    @Slot(object)
    def job_outcome(self,result):
        ok,value=result
        self.status.setText("Completed" if ok else "Failed — no completed archive or project was published")
        self.progress.setRange(0,1);self.progress.setValue(int(ok))
        if ok:self.done(value)
        else:
            self.log.appendPlainText(str(value))
            QMessageBox.warning(self,"Deployment operation failed",str(value))
    @Slot()
    def job_finished(self):
        job=self.job;self.job=None;self.tabs.setEnabled(True)
        if job:job.deleteLater()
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
    def reject(self):
        if self.job:
            QMessageBox.information(self,"Operation active","Finish the current operation before closing.");return
        super().reject()
    def closeEvent(self,event):
        if self.job:
            QMessageBox.information(self,"Operation active","Finish the current operation before closing.");event.ignore();return
        super().closeEvent(event)

def run(root):
    qt=QApplication.instance() or QApplication([sys.argv[0]])
    qt.setApplicationName("Dashboard Backup & Restore")
    window=Manager(root)
    window.show()
    return qt.exec()
