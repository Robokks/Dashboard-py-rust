"""Actual native backup dialog: topmost, asynchronous job and cooperative cancel."""
import os
import tempfile
import time
from pathlib import Path
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from PySide6.QtTest import QTest
import sys
from unittest.mock import patch
from desktop.deployment_ui import Manager
from desktop.configuration.data_layout import DataLayout
from desktop.storage.store import Store
from desktop.security.project_lock import ProjectLock

ROOT=Path(__file__).resolve().parents[1]
def wait(predicate, timeout=30):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        QApplication.processEvents();time.sleep(.01)
        if predicate():return
    raise AssertionError("Native backup operation did not finish")

def main():
    qt=QApplication([])
    errors=[]
    old_hook=sys.excepthook
    sys.excepthook=lambda kind,value,tb:errors.append((kind.__name__,str(value)))
    qt.setQuitOnLastWindowClosed(False)
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp);project=root/"seal-press-demo";project.mkdir()
        layout=DataLayout.open(project,"organized")
        store=Store(layout.folder("database")/"sim.sqlite")
        try:
            row=store.register("qa","QA","P","M");store.report("qa-report",row["id"],{"value":1});store.end(row["id"])
        finally:store.close()
        window=Manager(ROOT);window.show()
        assert window.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
        def close_and_reopen(action):
            assert "done" not in window.__dict__, "Job callback shadows QDialog.done"
            action()
            wait(lambda:not window.isVisible())
            assert window.result()==QDialog.DialogCode.Rejected
            assert not errors,errors
            window.show()
        close_and_reopen(lambda:QTest.mouseClick(window.close_button,Qt.MouseButton.LeftButton))
        window.source.setText(str(project));window.dest.setText(str(root/"qa.zip"))
        # Reproduce the customer's screenshot: active project lock, then retry.
        lock=ProjectLock(project);lock.acquire()
        try:
            window.create.click()
            wait(lambda:window.job is None)
            assert "Project is open" in window.status.text()
            assert "Project is in use" in window.log.toPlainText()
            assert window.close_button.isEnabled() and window.return_dashboard.isEnabled()
            assert not (root/"qa.zip").exists()
            close_and_reopen(lambda:QTest.mouseClick(window.close_button,Qt.MouseButton.LeftButton))
        finally:lock.close()
        window.create.click();assert window.job is not None
        assert window.cancel.isEnabled() and window.close_button.isEnabled()
        ticks=[];timer=QTimer();timer.setInterval(10);timer.timeout.connect(lambda:ticks.append(1));timer.start()
        wait(lambda:window.job is None);timer.stop()
        assert (root/"qa.zip").exists(),window.log.toPlainText()
        assert "VERIFIED BACKUP" in window.log.toPlainText()
        assert window.close_button.isEnabled()
        close_and_reopen(lambda:QTest.mouseClick(window.close_button,Qt.MouseButton.LeftButton))
        # Verify and restore also install completion callbacks. Exercise the
        # real QDialog reject path after each, including keyboard Escape.
        window.tabs.setCurrentIndex(1)
        window.archive.setText(str(root/"qa.zip"))
        window.verify.click()
        wait(lambda:window.job is None)
        assert "CHECKSUMS VERIFIED" in window.log.toPlainText()
        close_and_reopen(lambda:QTest.keyClick(window,Qt.Key.Key_Escape))
        target=root/"restored";target.mkdir()
        window.target.setText(str(target))
        with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes):
            window.restore.click()
        wait(lambda:window.job is None)
        assert "RESTORE VERIFIED" in window.log.toPlainText(),window.log.toPlainText()
        close_and_reopen(window.close)
        # A real native worker is cancelled through its UI. No modal sleep or GUI blocking.
        def cancellable(progress):
            for n in range(10000):
                progress(str(n));time.sleep(.005)
        window.start("Cancel check",cancellable,lambda _:None)
        QTimer.singleShot(100,window.cancel.click)
        wait(lambda:window.job is None)
        assert "Cancelled" in window.status.text()
        assert window.close_button.isEnabled()
        close_and_reopen(lambda:QTest.keyClick(window,Qt.Key.Key_Escape))
        # Close during an active worker must cancel, clean up and close only
        # after the worker exits, never terminate a database/file operation.
        window.start("Close during backup",cancellable,lambda _:None)
        QTest.mouseClick(window.close_button,Qt.MouseButton.LeftButton)
        wait(lambda:window.job is None and not window.isVisible())
        assert "Cancelled" in window.status.text()
        assert not errors,errors
        window.show()
        out=ROOT/"qa-results";out.mkdir(exist_ok=True)
        assert window.grab().save(str(out/"native-backup-manager.png"))
        window.close()
        assert not window.isVisible() and not errors,errors
    sys.excepthook=old_hook
if __name__=="__main__":main()
