"""Actual independent OS processes exercise Qt local IPC and stale owner recovery."""
import os
import subprocess
import sys
import time
import uuid
import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QCoreApplication
from desktop.security.native_instance import InstanceGate,request_local

WORKER=r"""
import sys
from PySide6.QtCore import QCoreApplication,QTimer
from desktop.security.native_instance import InstanceGate
identity,kind=sys.argv[1:]
app=QCoreApplication([])
def handle(msg):
    if msg.get("op")=="activate":
        print("ACTIVATED",flush=True)
        return {"ok":True}
    if msg.get("op")=="quit":
        QTimer.singleShot(0,app.quit);return {"ok":True}
    return {"ok":False}
gate=InstanceGate(identity,kind,handle)
try:
    if not gate.enter():
        print("SECONDARY",flush=True)
    else:
        print("PRIMARY",flush=True)
        QTimer.singleShot(20000,app.quit)
        app.exec()
finally:gate.close()
"""

def test_duplicate_launch_activates_existing_and_crash_recovery():
    app=QCoreApplication.instance() or QCoreApplication([])
    identity="qa-"+uuid.uuid4().hex
    def start(kind):
        return subprocess.Popen([sys.executable,"-u","-c",WORKER,identity,kind],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    workers=[]
    try:
        first=start("report_viewer");workers.append(first)
        for _ in range(60):
            if request_local(identity,"report_viewer",{"op":"activate"},150):break
            time.sleep(.05)
        else:pytest.fail("Primary IPC unavailable")
        second=start("report_viewer");workers.append(second)
        out,err=second.communicate(timeout=15)
        assert second.returncode==0 and "SECONDARY" in out,(out,err)
        assert first.poll() is None
        other=start("data_viewer");workers.append(other)
        for _ in range(60):
            if request_local(identity,"data_viewer",{"op":"activate"},150):break
            time.sleep(.05)
        else:pytest.fail("Independent data viewer unavailable")
        assert other.poll() is None
        assert request_local(identity,"report_viewer",{"op":"activate"})=={"ok":True}
        first.kill();first.communicate(timeout=5)
        replacement=start("report_viewer");workers.append(replacement)
        for _ in range(60):
            if request_local(identity,"report_viewer",{"op":"activate"},150):break
            time.sleep(.05)
        else:pytest.fail("Crash recovery failed")
        assert request_local(identity,"report_viewer",{"op":"quit"})=={"ok":True}
        out,err=replacement.communicate(timeout=10)
        assert replacement.returncode==0 and "PRIMARY" in out,(out,err)
    finally:
        for proc in workers:
            if proc.poll() is None:proc.kill()
            proc.communicate(timeout=5)
