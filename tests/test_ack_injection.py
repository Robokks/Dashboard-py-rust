"""Fault injection verifies commit-before-ACK and no duplicate insertion."""
import os
from pathlib import Path
from fastapi.testclient import TestClient
from desktop.app import app
def test_retry_does_not_duplicate(tmp_path,monkeypatch):
    path=Path("core/target/release")/("dashboard-core.exe" if os.name=="nt" else "dashboard-core")
    assert path.exists()
    monkeypatch.setenv("DASHBOARD_CORE",str(path.resolve()))
    monkeypatch.setenv("DASHBOARD_DATA",str(tmp_path))
    monkeypatch.setenv("DASHBOARD_BOOTSTRAP_PASSWORD","ack-retry-password")
    monkeypatch.setenv("DASHBOARD_AUTO_COMMANDS","0")
    with TestClient(app) as c:
        assert c.post("/api/login",json={"name":"admin","password":"ack-retry-password"}).status_code==200
        def send(action,**kw):
            r=c.post("/api/sim",json={"action":action,**kw});assert r.status_code==200,r.text
            return r.json()
        send("start");send("request",command=1);send("barcode",serial="001",part="P",model="M")
        send("request",command=2);uid=send("timestamp")["test"]["id"]
        send("inject_ack_failure",count=2);send("request",command=6)
        state=send("datalog")
        assert state["ack_retries"]==2
        assert state["telegram"]["pc_ack"]==6
        assert len(c.get("/api/reports/"+uid).json()["report"])==1
        send("stop")
