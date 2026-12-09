from fastapi.testclient import TestClient
from applications.service import create_app,ROOT
from desktop.configuration.profile import load_profile
from desktop.security.auth import Accounts
from desktop.security.project_lock import ProjectLock
from desktop.storage import open_storage
import pytest

@pytest.fixture
def project(tmp_path,monkeypatch):
    monkeypatch.setenv("DASHBOARD_DATA",str(tmp_path))
    monkeypatch.setenv("DASHBOARD_BOOTSTRAP_PASSWORD","test-admin-password")
    monkeypatch.setenv("DASHBOARD_DB_BACKEND","sqlite")
    root=tmp_path/load_profile(ROOT)["id"];root.mkdir()
    a=Accounts(root)
    a.create("admin","reader","test-reader-password","Operator",["reports"])
    db=open_storage(root/"sim.sqlite","sqlite")
    row=db.register("req","001","P","M");db.report("report",row["id"],{"speed":10});db.end(row["id"]);db.close()
    return root,row["id"]

def sign_in(c,name="admin",password="test-admin-password"):
    return c.post("/api/login",json={"name":name,"password":password})

def test_viewer_isolation(project):
    root,uid=project
    with TestClient(create_app("report_viewer")) as c:
        assert c.get("/api/reports").status_code==401
        assert sign_in(c,"reader","test-reader-password").status_code==200
        assert c.get("/api/reports/"+uid).json()["report"]==[{"speed":10}]
        assert c.get("/api/reports/"+uid+"/export/xlsx").content.startswith(b"PK")
        assert c.post("/api/sim",json={"action":"start"}).status_code==404
        assert c.get("/api/users").status_code==404
        assert c.post("/api/logout").status_code==200
        assert c.get("/api/reports").status_code==401
    with TestClient(create_app("data_viewer")) as c:
        assert sign_in(c,"reader","test-reader-password").status_code==401
        assert sign_in(c).status_code==200
        assert c.get("/api/logs").json()==[]
        assert c.get("/api/reports").status_code==404

def test_account_lock_and_revocation(project):
    root,uid=project
    with TestClient(create_app("user_manager")) as manager,TestClient(create_app("report_viewer")) as viewer:
        assert sign_in(manager).status_code==200
        assert sign_in(viewer,"reader","test-reader-password").status_code==200
        lock=ProjectLock(root);lock.acquire()
        try:assert manager.request("DELETE","/api/users",json={"name":"reader"}).status_code==409
        finally:lock.close()
        assert manager.request("DELETE","/api/users",json={"name":"reader"}).status_code==200
        assert viewer.get("/api/reports").status_code==401
        assert manager.post("/api/login",headers={"Origin":"https://evil.invalid"},json={}).status_code==403

def test_report_query_nlp_and_bulk(project):
    root,uid=project
    with TestClient(create_app("report_viewer")) as c:
        assert c.post("/api/reports/query",json={"filters":{}}).status_code==401
        assert sign_in(c,"reader","test-reader-password").status_code==200
        q=c.post("/api/reports/nlp",json={"query":"Find serial 001 and export PDF"}).json()
        assert q["filters"]=={"serial":"001"} and q["actions"]==["pdf"]
        d=c.post("/api/reports/query",json={"filters":q["filters"]}).json()
        assert len(d["rows"])==1 and d["summary"]["counts"]["unknown"]==1
        assert c.post("/api/reports/bulk/xlsx",json={"filters":q["filters"],"mode":"summary"}).content.startswith(b"PK")
        assert c.post("/api/reports/bulk/pdf",json={"filters":q["filters"],"mode":"summary"}).content.startswith(b"%PDF")
        assert c.post("/api/reports/query",json={"filters":{"sql":"select *"}}).status_code==400
