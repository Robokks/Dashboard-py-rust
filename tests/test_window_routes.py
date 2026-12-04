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
        for tool in ("download","settings","popups","tags","diag","reports","logs","users","sim","fault"):
            assert client.get("/tools/"+tool).status_code==200
        assert client.get("/tools/unknown").status_code==404
        assert client.post("/api/users",json={"name":"viewer","password":"viewer-password-123","role":"Operator","permissions":["view"]}).status_code==200
        client.post("/api/logout")
        assert client.post("/api/login",json={"name":"viewer","password":"viewer-password-123"}).status_code==200
        for tool in ("download","settings","popups","tags","reports","logs","users","sim"):
            assert client.get("/tools/"+tool).status_code==403
        assert client.get("/tools/diag").status_code==200
