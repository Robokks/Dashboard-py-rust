"""Qt update timeout, cancellation and cleanup regression (no network access)."""
import hashlib
import json
import os
if os.name != "nt":
    os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import pytest
pytest.importorskip("PySide6")
from PySide6.QtCore import QObject,Signal
from PySide6.QtNetwork import QNetworkReply
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from desktop import ota,ota_ui

class Reply(QObject):
    readyRead=Signal()
    finished=Signal()
    def __init__(self):
        super().__init__()
        self.done=False
        self.aborted=False
        self.buffer=b""
    def setReadBufferSize(self,_):pass
    def isFinished(self):return self.done
    def abort(self):
        self.aborted=True
        self.done=True
        self.finished.emit()
    def readAll(self):
        data,self.buffer=self.buffer,b""
        return data
    def error(self):return QNetworkReply.NetworkError.NoError
    def feed(self,data):
        self.buffer=data
        self.readyRead.emit()
    def complete(self):
        self.done=True
        self.finished.emit()

class Manager:
    def get(self,request):
        self.reply=Reply()
        return self.reply

@pytest.fixture(scope="module")
def qt_application():
    application=QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    yield application

def new_dialog(application):
    dialog=ota_ui.UpdateDialog(None)
    dialog.manager=Manager()
    return application,dialog

def test_update_check_can_cancel_close_and_timeout(monkeypatch,qt_application):
    app,d=new_dialog(qt_application)
    d.start_check()
    first=d.reply
    assert not d.check_button.isEnabled() and d.close_button.isEnabled()
    d.reject()
    assert first.aborted and d.reply is None and d.check_button.isEnabled()
    d.start_check()
    second=d.reply
    d.cancel_button.click()
    assert second.aborted and "cancelled" in d.status.text()
    monkeypatch.setattr(ota_ui,"CHECK_TIMEOUT_MS",20)
    d.start_check()
    third=d.reply
    QTest.qWait(150)
    assert third.aborted and "timed out" in d.status.text() and d.check_button.isEnabled()
    d.close()

def test_update_success_then_cancel_download(tmp_path,monkeypatch,qt_application):
    app,d=new_dialog(qt_application)
    d.start_check()
    tag="v99.0.0"
    payload=b"installer"
    metadata={"tag_name":tag,"assets":[{"name":ota.ASSET,
        "browser_download_url":f"https://github.com/{ota.REPOSITORY}/releases/download/{tag}/{ota.ASSET}",
        "size":len(payload),"digest":"sha256:"+hashlib.sha256(payload).hexdigest()}]}
    reply=d.reply
    reply.feed(json.dumps(metadata).encode())
    reply.complete()
    assert d.download_button.isEnabled() and d.release["tag"]==tag
    folder=tmp_path/"update";folder.mkdir()
    monkeypatch.setattr(ota.tempfile,"mkdtemp",lambda **kw:str(folder))
    d.start_download()
    reply=d.reply
    reply.feed(b"inst")
    assert d.transfer.pending.is_file()
    d.close_button.click()
    assert reply.aborted and not folder.exists() and d.path is None
    folder.mkdir()
    d.start_download()
    reply=d.reply
    reply.feed(payload);reply.complete()
    assert d.path.read_bytes()==payload and d.folder_button.isEnabled()
    d.close()
