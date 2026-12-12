"""Native demo activation and expiry notices."""
from datetime import datetime,timezone
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication,QInputDialog,QMessageBox
from .demo_license import guard,LicenseError
def prepare(root,*,force=False):
    current=guard(root)
    if current is None:
        if force:QMessageBox.information(None,"Demo licence","Normal production build. Use a separately packaged demo edition.")
        return None
    try:
        claims=current.check()
        if not force:return current
        reason="Valid until "+datetime.fromtimestamp(claims["expires_at"],timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (LicenseError,OSError,RuntimeError) as exc:reason=str(exc)
    QApplication.clipboard().setText(current.device)
    while True:
        token,ok=QInputDialog.getMultiLineText(None,"Demo licence activation",reason+"\n\nDevice ID (copied to clipboard): "+current.device+"\nPaste signed demo licence key:")
        if not ok:raise LicenseError("Demo licence activation cancelled")
        try:
            claims=current.check(token)
            QMessageBox.information(None,"Demo licence activated","Expires: "+datetime.fromtimestamp(claims["expires_at"],timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
            return current
        except (LicenseError,OSError,RuntimeError) as exc:reason=str(exc)
def monitor(qt,current,window):
    if current is None:return None
    timer=QTimer(window);timer.setInterval(5000)
    def check():
        try:current.check()
        except (LicenseError,OSError,RuntimeError) as exc:
            timer.stop()
            window.setEnabled(False)
            note=QMessageBox(QMessageBox.Icon.Warning,"Demo licence",str(exc)+"\nThe simulator demo will close. Backup & Restore remains available offline.",QMessageBox.StandardButton.Ok,window)
            note.finished.connect(lambda _:qt.quit())
            note.show()
            QTimer.singleShot(10000,qt.quit)
    timer.timeout.connect(check);timer.start()
    return timer
