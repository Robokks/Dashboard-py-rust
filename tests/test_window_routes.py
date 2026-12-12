"""Login and tool windows must respect the same server-side authorization."""
import os
import re
from pathlib import Path
from fastapi.testclient import TestClient
from desktop.app import app

def test_window_permissions_and_navigation(tmp_path, monkeypatch):
    exe=Path("core/target/release")/("dashboard-core.exe" if os.name=="nt" else "dashboard-core")
    assert exe.exists()
    monkeypatch.setenv("DASHBOARD_CORE",str(exe.resolve()))
    monkeypatch.setenv("DASHBOARD_DATA",str(tmp_path))
    monkeypatch.setenv("DASHBOARD_BOOTSTRAP_PASSWORD","window-test-password")
    with TestClient(app) as client:
        r=client.get("/",follow_redirects=False)
        assert r.status_code==303 and r.headers["location"]=="/login"
        assert client.get("/tools/reports").status_code==401
        assert client.post("/api/login",json={"name":"admin","password":"window-test-password"}).status_code==200
        body=client.get("/").text
        selector = re.search(r'<select id="operatorScreen"[^>]*>(.*?)</select>', body, re.S)
        assert selector and re.findall(r'<option value="([^"]+)"', selector[1]) == ['main', 'trend', 'digital']
        assert 'id="loginForm"' not in body
        assert 'id="reports"' not in body
        for tool in ("download","settings","barcode","profiles","popups","tags","diag","reports","logs","users","sim","fault","sequence_ids","backup"):
            assert client.get("/tools/"+tool).status_code==200
        assert client.get("/tools/unknown").status_code==404
        from desktop.configuration.sequence_ids import export_xlsx
        catalog={"steps":{"2":"Waiting for part"},"interlocks":{"101":"Guard open"}}
        assert client.post("/api/sequence-ids/preview",content=export_xlsx(catalog)).json()==catalog
        assert client.put("/api/sequence-ids",json=catalog).json()["restart_required"]
        assert client.get("/api/sequence-ids").json()["catalog"]==catalog
        assert client.get("/api/sequence-ids/export").status_code==200
        from desktop.recording.automatic_outputs import DEFAULT
        assert client.get("/api/automatic-outputs").json()["config"]==DEFAULT
        assert client.put("/api/automatic-outputs",json={**DEFAULT,"retention_days":0}).status_code==400
        assert client.put("/api/automatic-outputs",json={**DEFAULT,"retention_days":400}).json()["config"]["retention_days"]==400
        assert client.get("/api/features").json()=={"nlp_enabled":True}
        assert client.put("/api/features",json={"nlp_enabled":False}).status_code==200
        assert client.post("/api/reports/nlp",json={"query":"show today"}).status_code==403
        assert client.put("/api/features",json={"nlp_enabled":True}).status_code==200
        assert client.post("/api/reports/nlp",json={"query":"show today"}).status_code==200
        assert client.put("/api/features",json={"nlp_enabled":"false"}).status_code==400
        before=client.get("/api/settings").json()
        changed={k:v for k,v in before["barcode"].items() if k!="mapping"}
        changed["baud"]=19200
        assert client.put("/api/settings/recipes",json={"mapping":{"QA":"DEMO"}}).status_code==200
        assert client.put("/api/settings/barcode",json={"barcode":changed}).status_code==200
        logs={k:before[k] for k in ("regular","critical")}
        logs["regular"]["interval_ms"]=125
        assert client.put("/api/settings/logging",json=logs).status_code==200
        saved=client.get("/api/settings").json()
        assert saved["barcode"]["baud"]==19200 and saved["regular"]["interval_ms"]==125
        assert saved["recipes"]==before["recipes"]
        assert saved["barcode"]["mapping"]=={"QA":"DEMO"}
        assert client.put("/api/settings/barcode",json={"barcode":{**changed,"mapping":{}}}).status_code==400
        assert client.put("/api/settings/recipes",json={"mapping":{"QA":"UNKNOWN"}}).status_code==400
        assert client.put("/api/settings/recipes",json={"recipes":{},"mapping":{}}).status_code==400
        assert client.get("/api/settings").json()["barcode"]["mapping"]=={"QA":"DEMO"}
        assert client.get("/api/settings").json()["recipes"]==before["recipes"]
        assert client.put("/api/settings/logging",json={"barcode":changed}).status_code==400
        assert client.post("/api/users",json={"name":"viewer","password":"viewer-password-123","role":"Operator","permissions":["view"]}).status_code==200
        assert client.put("/api/operators",json={"operators":[{"id":"QA01","name":"QA Operator"}]}).status_code==200
        client.post("/api/logout")
        assert client.post("/api/login",json={"name":"viewer","password":"viewer-password-123"}).status_code==200
        assert client.get("/tools/fault").status_code==401
        assert client.post("/api/operator-selection",json={"id":"QA01"}).status_code==200
        for tool in ("download","settings","barcode","profiles","popups","tags","reports","logs","users","sim","sequence_ids","backup"):
            assert client.get("/tools/"+tool).status_code==403
        assert client.put("/api/features",json={"nlp_enabled":False}).status_code==403
        assert client.get("/api/sequence-ids").status_code==403
        assert client.get("/tools/diag").status_code==403
        assert client.get("/tools/fault").status_code==200
        assert client.get("/api/io").status_code==200  # main overview still consumes telemetry
        assert client.put("/api/settings/barcode",json={"barcode":changed}).status_code==403
