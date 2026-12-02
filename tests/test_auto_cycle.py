"""Verify simulator commands 2 and 6 execute without GUI actions."""
import os,time
from pathlib import Path
from fastapi.testclient import TestClient
from desktop.app import app

def test_automatic_command_cycle(tmp_path,monkeypatch):
    path=Path("core/target/release")/("dashboard-core.exe" if os.name=="nt" else "dashboard-core")
    assert path.exists()
    monkeypatch.setenv("DASHBOARD_CORE",str(path.resolve()))
    monkeypatch.setenv("DASHBOARD_DATA",str(tmp_path))
    monkeypatch.setenv("DASHBOARD_BOOTSTRAP_PASSWORD","automatic-test-password")
    monkeypatch.setenv("DASHBOARD_AUTO_COMMANDS","1")
    with TestClient(app) as c:
        assert c.post("/api/login",json={"name":"admin","password":"automatic-test-password"}).status_code==200
        def send(action,**kw):
            r=c.post("/api/sim",json={"action":action,**kw})
            assert r.status_code==200,r.text
            return r.json()
        def wait_ack(command):
            for _ in range(100):
                s=c.get("/api/state").json()
                if s["telegram"].get("pc_ack")==command and s["telegram"].get("pc_command")==0:return s
                time.sleep(.05)
            raise AssertionError("Command acknowledgement timed out")
        send("start");send("request",command=1);send("barcode",serial="AUTO001",part="P",model="M")
        send("request",command=2);uid=wait_ack(2)["test"]["id"]
        send("request",command=6);wait_ack(6)
        assert len(c.get("/api/reports/"+uid).json()["report"])==1
        send("stop")
