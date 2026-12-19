import os,time
from pathlib import Path
from fastapi.testclient import TestClient
from desktop.app import app

def test_apply_persist_and_download_groups(tmp_path,monkeypatch):
    binary=Path("core/target/release")/("dashboard-core.exe" if os.name=="nt" else "dashboard-core")
    assert binary.exists()
    monkeypatch.setenv("DASHBOARD_CORE",str(binary.resolve()))
    monkeypatch.setenv("DASHBOARD_DATA",str(tmp_path))
    monkeypatch.setenv("DASHBOARD_BOOTSTRAP_PASSWORD","mapping-test-password")
    monkeypatch.setenv("DASHBOARD_PROFILE","seal-press-demo")
    def login(c):
        assert c.post("/api/login",json={"name":"admin","password":"mapping-test-password"}).status_code==200
        for _ in range(100):
            if c.get("/api/state").json()["telegram"].get("connected"):return
            time.sleep(.03)
        raise AssertionError("Simulator not connected")
    with TestClient(app) as c:
        login(c)
        m=c.get("/api/tags/editor").json()["slmp"]
        m["blocks"]["telegram"]["array_address"]="D1600[20]"
        m["rows"]=[r for r in m["rows"] if r["sheet"]!="Telegram" or r["index"]<20]
        assert c.put("/api/tags/editor",json={"mode":"slmp","value":m}).status_code==200
        assert c.post("/api/tags/apply-simulator").status_code==200
        assert c.get("/api/tags/editor").json()["active"]==m
        r=c.post("/api/sim",json={"action":"download","recipe":"DEMO","groups":["profile","setup","calibration","trip_limits"]})
        assert r.status_code==200,r.text
        assert len(r.json()["transfer_receipts"])==5
        assert c.post("/api/sim",json={"action":"start"}).status_code==200
        assert c.post("/api/tags/apply-simulator").status_code==409
        def send(action,**kw):
            r=c.post("/api/sim",json={"action":action,**kw})
            assert r.status_code==200,r.text
            return r.json()
        send("request",command=1)
        state=send("barcode",serial="ARRAY-001",part="P",model="M")
        assert state["telegram"]["pc_ack"]==1
        assert [r["group"] for r in state["transfer_receipts"]]==["profile","serial","part","model","pc_ack"]
        send("stop")
    with TestClient(app) as c:
        login(c)
        assert c.get("/api/tags/editor").json()["active"]["blocks"]["telegram"]["array_address"]=="D1600[20]"
