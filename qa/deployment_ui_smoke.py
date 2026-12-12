"""Actual native backup dialog: topmost, asynchronous job and cooperative cancel."""
import os
import tempfile
import time
from pathlib import Path
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QApplication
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
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp);project=root/"seal-press-demo";project.mkdir()
        layout=DataLayout.open(project,"organized")
        store=Store(layout.folder("database")/"sim.sqlite")
        try:
            row=store.register("qa","QA","P","M");store.report("qa-report",row["id"],{"value":1});store.end(row["id"])
        finally:store.close()
        window=Manager(ROOT);window.show()
        assert window.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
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
            window.close_button.click()
            assert not window.isVisible()
            window.show()
        finally:lock.close()
        window.create.click();assert window.job is not None
        assert window.cancel.isEnabled() and not window.close_button.isEnabled()
        ticks=[];timer=QTimer();timer.setInterval(10);timer.timeout.connect(lambda:ticks.append(1));timer.start()
        wait(lambda:window.job is None);timer.stop()
        assert (root/"qa.zip").exists(),window.log.toPlainText()
        assert "VERIFIED BACKUP" in window.log.toPlainText()
        assert window.close_button.isEnabled()
        # A real native worker is cancelled through its UI. No modal sleep or GUI blocking.
        def cancellable(progress):
            for n in range(10000):
                progress(str(n));time.sleep(.005)
        window.start("Cancel check",cancellable,lambda _:None)
        QTimer.singleShot(100,window.cancel.click)
        wait(lambda:window.job is None)
        assert "Cancelled" in window.status.text()
        assert window.close_button.isEnabled()
        out=ROOT/"qa-results";out.mkdir(exist_ok=True)
        assert window.grab().save(str(out/"native-backup-manager.png"))
        window.close()
if __name__=="__main__":main()
