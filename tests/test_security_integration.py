"""End-to-end negative authorization and export checks using Rust SIL."""
import os
from pathlib import Path
from fastapi.testclient import TestClient
from desktop.app import app
from desktop.viewers import excel
from openpyxl import load_workbook
from io import BytesIO

def test_formula_escape():
    book=load_workbook(BytesIO(excel(["serial"],[["  =1+2"]])))
    assert book.active["A2"].data_type!="f"

def test_auth_and_integration(tmp_path,monkeypatch):
    exe=Path("core/target/release")/("dashboard-core.exe" if os.name=="nt" else "dashboard-core")
    assert exe.exists(),"Build Rust executable before integration tests"
    monkeypatch.setenv("DASHBOARD_AUTO_COMMANDS","0")
    monkeypatch.setenv("DASHBOARD_CORE",str(exe.resolve()))
    monkeypatch.setenv("DASHBOARD_DATA",str(tmp_path))
    monkeypatch.setenv("DASHBOARD_BOOTSTRAP_PASSWORD","integration-password")
    with TestClient(app) as c:
        assert c.get("/api/state").status_code==401
        assert c.post("/api/login",headers={"Origin":"https://evil.invalid"},json={"name":"admin","password":"integration-password"}).status_code==403
        assert c.post("/api/login",json={"name":"admin","password":"integration-password"}).status_code==200
        assert c.put("/api/operators",json={"operators":[{"id":"QA01","name":"QA Operator"}]}).status_code==200
        workbook=c.get("/api/tags/workbook")
        assert workbook.status_code==200
        assert c.put("/api/tags/workbook",content=workbook.content).status_code==200
        def send(action,**kw):
            res=c.post("/api/sim",json={"action":action,**kw})
            assert res.status_code==200,res.text
            return res.json()
        send("start");send("request",command=1);send("barcode",serial="123",part="P",model="M")
        send("request",command=2);uid=send("timestamp")["test"]["id"]
        occurrence=send("popup",id=105)["popup"]["occurrence"]
        before_clear=send("popup_response",id=105,occurrence=occurrence,button="OK")
        assert before_clear["popup"]["id"]==105

        mismatch=c.post("/api/sim",json={"action":"clear_popup","id":105,"trigger":"popup_id","value":106})
        assert mismatch.status_code==409,mismatch.text
        assert c.get("/api/state").json()["popup"]==before_clear["popup"]

        cleared=send("clear_popup",id=105,trigger="popup_id",value=105)
        assert cleared["popup"] is None
        assert cleared["telegram"]["sequence_on"] is True
        assert cleared["telegram"]["pc_ack"]==before_clear["telegram"]["pc_ack"]
        assert cleared["sim_writes"]==before_clear["sim_writes"]

        send("request",command=6);assert send("datalog")["telegram"]["pc_ack"]==6
        send("stop")
        detail=c.get("/api/reports/"+uid).json()
        assert detail["general"]["operator"]=="admin"
        assert len(detail["report"])==1
        assert c.get("/api/reports/"+uid+"/export/xlsx").content.startswith(b"PK")
        assert c.get("/api/reports/"+uid+"/export/pdf").content.startswith(b"%PDF")
        assert c.post("/api/backup").status_code==200
        assert c.post("/api/users",json={"name":"reader","password":"reader-password-123","role":"Operator","permissions":["view"]}).status_code==200
        c.post("/api/logout");assert c.post("/api/login",json={"name":"reader","password":"reader-password-123"}).status_code==200
        assert c.get("/api/state").status_code==401
        assert c.post("/api/operator-selection",json={"id":"QA01"}).status_code==200
        assert c.get("/api/state").status_code==200
        assert c.get("/api/settings").status_code==403
        assert c.post("/api/sim",json={"action":"start"}).status_code==403
        assert c.post("/api/sim",json={"action":"download","recipe":"DEMO","groups":["profile"]}).status_code==403
        assert c.post("/api/sim",json={"action":"barcode","serial":"NO_REQUEST"}).status_code==409
        assert app.state.runtime.operator_actor=="reader"
        assert c.get("/api/reports").status_code==403
