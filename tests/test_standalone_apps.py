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
        exported=c.get("/api/reports/"+uid+"/export/xlsx")
        assert exported.content.startswith(b"PK")
        assert exported.headers["content-disposition"].startswith("attachment; filename=Individual_Report_001_")
        assert exported.headers["content-disposition"].endswith(".xlsx")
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
        exported=c.post("/api/reports/bulk/pdf",json={"filters":q["filters"],"mode":"summary"})
        assert exported.content.startswith(b"%PDF")
        assert exported.headers["content-disposition"].startswith("attachment; filename=Summary_Report_")
        assert exported.headers["content-disposition"].endswith(".pdf")
        assert c.post("/api/reports/query",json={"filters":{"sql":"select *"}}).status_code==400


def test_nlp_optional_in_independent_report_viewer(project):
    from desktop.configuration import features
    root,_=project
    with TestClient(create_app("report_viewer")) as c:
        assert sign_in(c,"reader","test-reader-password").status_code==200
        assert c.get("/api/features").json()=={"nlp_enabled":True}
        features.save(root,{"nlp_enabled":False})
        assert c.get("/api/features").json()=={"nlp_enabled":False}
        assert c.post("/api/reports/nlp",json={"query":"Find serial 001"}).status_code==403
        assert c.post("/api/reports/query",json={"filters":{"serial":"001"}}).status_code==200
        features.save(root,{"nlp_enabled":True})
        assert c.post("/api/reports/nlp",json={"query":"Find serial 001"}).status_code==200

def test_report_http_injection_rejected_or_literal(project):
    root,uid=project
    with TestClient(create_app("report_viewer")) as c:
        assert sign_in(c,"reader","test-reader-password").status_code==200
        for route in ("/api/reports/query","/api/reports/bulk/xlsx","/api/reports/bulk/pdf"):
            for f in ({"sql":"SELECT * FROM master"},{"group_by":"serial; SELECT 1"},{"metric":"unknown"},{"repeat_no":"0 OR 1=1"},{"from_date":"2026-12-09' OR '1'='1"},{"include_shift":[1]},{"exclude_serial":"not-a-list"}):
                assert c.post(route,json={"filters":f,"mode":"summary"}).status_code==400
        for probe in ("' OR '1'='1","x' UNION SELECT NULL --","x'; SELECT * FROM master; --"):
            for field in ("serial","model","shift","operator"):
                r=c.post("/api/reports/query",json={"filters":{field:probe}})
                assert r.status_code==200 and r.json()["rows"]==[]
            r=c.post("/api/reports/nlp",json={"query":"Find serial "+probe})
            assert r.status_code==400
        r=c.post("/api/reports/nlp",json={"query":'Find serial "x OR 1=1" and export PDF'})
        assert r.status_code==200
        assert c.post("/api/reports/query",json={"filters":r.json()["filters"]}).json()["rows"]==[]
        assert c.get("/api/reports/"+uid).status_code==200
        assert len(c.get("/api/reports").json())==1


@pytest.mark.parametrize("kind",["report_viewer","data_viewer"])
def test_native_handoff_and_sticky_signout(project,kind):
    from desktop.security.native_sessions import DashboardDelegation,ViewerDelegation
    root,_=project
    accounts=Accounts(root,bootstrap=False)
    parent=accounts.login("admin","test-admin-password")
    broker=DashboardDelegation(accounts);broker.login(parent)
    viewer=ViewerDelegation(kind,broker.handle)
    with TestClient(create_app(kind,viewer)) as c:
        assert c.get("/api/me").status_code==401
        assert c.post("/api/native-login",follow_redirects=False).headers["location"]=="/login"
        ticket=viewer.prepare();assert ticket
        response=c.post("/api/native-login",headers={"X-Native-Login":ticket,"Origin":"null"},follow_redirects=False)
        assert response.status_code==200 and "Opening viewer" in response.text
        assert "samesite=strict" in response.headers["set-cookie"].lower()
        assert c.get("/api/me").json()["name"]=="admin"
        assert viewer.exchange(ticket) is None
        assert c.post("/api/logout").status_code==200
        assert viewer.blocked and viewer.prepare() is None
        assert c.get("/",follow_redirects=False).headers["location"]=="/login"
        assert c.get("/api/me").status_code==401
        assert sign_in(c).status_code==200 # explicit credentials remain allowed
        assert c.get("/api/me").status_code==200
    fresh=ViewerDelegation(kind,broker.handle)
    with TestClient(create_app(kind,fresh)) as c:
        ticket=fresh.prepare();assert ticket
        assert c.post("/api/native-login",headers={"X-Native-Login":ticket},follow_redirects=False).status_code==200
        broker.logout(parent)
        assert c.get("/api/me").status_code==401
        assert fresh.blocked and fresh.prepare() is None

def test_native_grants_are_audience_bound_and_permission_checked(project):
    from desktop.security.native_sessions import DashboardDelegation,ViewerDelegation
    root,_=project;accounts=Accounts(root,bootstrap=False)
    broker=DashboardDelegation(accounts)
    broker.login(accounts.login("reader","test-reader-password"))
    assert ViewerDelegation("report_viewer",broker.handle).prepare() is None # no dashboard view permission
    accounts.create("admin","limited","123","Operator",["view","reports"])
    token=accounts.login("limited","123");broker.login(token)
    grant=broker.handle({"op":"grant","kind":"report_viewer"})["grant"]
    assert broker.handle({"op":"validate","kind":"data_viewer","grant":grant})=={"ok":False}
    assert broker.handle({"op":"grant","kind":"data_viewer"})=={"ok":False}
    accounts.edit("admin","limited","","Operator",["view"])
    assert broker.handle({"op":"validate","kind":"report_viewer","grant":grant})=={"ok":False}


@pytest.mark.parametrize("kind",["report_viewer","data_viewer"])
def test_native_opaque_origin_is_scoped_and_one_use(project,kind):
    from desktop.security.native_sessions import DashboardDelegation,ViewerDelegation
    root,_=project
    accounts=Accounts(root,bootstrap=False)
    broker=DashboardDelegation(accounts);broker.login(accounts.login("admin","test-admin-password"))
    viewer=ViewerDelegation(kind,broker.handle)
    with TestClient(create_app(kind,viewer)) as c:
        ticket=viewer.prepare();assert ticket
        for origin in ("https://evil.invalid","http://127.0.0.1:12345"):
            assert c.post("/api/native-login",headers={"Origin":origin,"X-Native-Login":ticket},follow_redirects=False).status_code==403
        for endpoint in ("/api/login","/api/logout","/api/reports/query"):
            assert c.post(endpoint,headers={"Origin":"null"},json={}).status_code==403
        assert c.post("/api/native-login",headers={"Origin":"null","X-Native-Login":"invalid"},follow_redirects=False).headers["location"]=="/login"
        assert c.get("/api/me").status_code==401
        reply=c.post("/api/native-login",headers={"Origin":"null","X-Native-Login":ticket},follow_redirects=False)
        assert reply.status_code==200 and "Opening viewer" in reply.text
        assert c.get("/api/me").json()["name"]=="admin"
        assert c.post("/api/native-login",headers={"Origin":"null","X-Native-Login":ticket},follow_redirects=False).headers["location"]=="/login"
        assert c.post("/api/logout").status_code==200
        assert viewer.prepare() is None and c.get("/api/me").status_code==401


def test_standalone_servo_curves_and_exports(project, tmp_path, monkeypatch):
    from io import BytesIO
    from openpyxl import load_workbook
    from desktop.recording import servo_curves

    root,uid=project
    documents=tmp_path/"Documents"
    for side in servo_curves.FOLDERS.values():
        folder=documents/side
        folder.mkdir(parents=True)
        (folder/"001.csv").write_text(
            'Workpiece Serial Number,001\nCounter,0\nNumber of Sampling Data,2\n'
            'Position,Load\n[mm],[N]\n125,0\n126,8000\n',encoding="utf8")
    monkeypatch.setattr(servo_curves,"documents_folder",lambda:documents)
    with TestClient(create_app("report_viewer")) as c:
        assert c.get("/api/reports/demo-13/servo-curves?demo=true").status_code==401
        assert sign_in(c,"reader","test-reader-password").status_code==200
        demo=c.get("/api/reports/demo-13/servo-curves?demo=true")
        assert demo.status_code==200
        assert all(len(v["points"])==960 for v in demo.json().values())
        assert c.get("/api/reports/demo-999/servo-curves?demo=true").status_code==404
        assert c.get("/api/reports/"+uid+"/servo-curves?demo=true").status_code==404
        actual=c.get("/api/reports/"+uid+"/servo-curves")
        assert actual.status_code==200
        assert actual.json()["lh"]["points"]==[[125,0],[126,8000]]
        export=c.get("/api/reports/"+uid+"/export/xlsx")
        book=load_workbook(BytesIO(export.content))
        assert len(book["LH Distance Load"]._charts)==1
        demo_export=c.post("/api/reports/bulk/xlsx",json={"demo":True,"filters":{"serial":"DEMO-0014"},"mode":"reports"})
        assert demo_export.status_code==200
        book=load_workbook(BytesIO(demo_export.content))
        assert len(book["LH Distance Load"]._charts)==1
        assert len(book["RH Distance Load"]._charts)==1
        demo_pdf=c.post("/api/reports/bulk/pdf",json={"demo":True,"filters":{"serial":"DEMO-0014"},"mode":"reports"})
        assert demo_pdf.status_code==200 and demo_pdf.content.startswith(b"%PDF-")
