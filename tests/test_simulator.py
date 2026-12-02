"""SIL integration tests exercise the actual Rust executable through FastAPI."""
import os
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from desktop.app import app
def test_full_cycle(tmp_path,monkeypatch):
    path=Path("core/target/release")/("dashboard-core.exe" if os.name=="nt" else "dashboard-core")
    if not path.exists():pytest.skip("build Rust release first")
    monkeypatch.setenv("DASHBOARD_AUTO_COMMANDS","0")
    monkeypatch.setenv("DASHBOARD_CORE",str(path.resolve()))
    monkeypatch.setenv("DASHBOARD_DATA",str(tmp_path))
    monkeypatch.setenv("DASHBOARD_BOOTSTRAP_PASSWORD","test-password-123")
    with TestClient(app) as c:
        assert c.post("/api/login",json={"name":"admin","password":"test-password-123"}).status_code==200
        def send(action,**kw):
            r=c.post("/api/sim",json={"action":action,**kw})
            assert r.status_code==200,r.text
            return r.json()
        send("start");send("request",command=1)
        send("barcode",serial="001",part="P",model="M")
        send("request",command=2);s=send("timestamp")
        uid=s["test"]["id"]
        send("request",command=6);s=send("datalog")
        assert s["telegram"]["pc_ack"]==6
        assert len(c.get("/api/reports/"+uid).json()["report"])==1
        assert c.post("/api/sim",json={"action":"datalog"}).status_code==409
        send("fault",index=0,id=205)
        assert send("fault_ack")["telegram"]["faults"][0]==205
        send("clear_fault",index=0)
        send("stop")
        assert c.get("/api/reports/"+uid).json()["general"]["ended"]
        send("connect",enabled=False)
        assert c.post("/api/sim",json={"action":"start"}).status_code==409
