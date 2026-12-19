import pytest
from desktop.security.auth import Accounts
from desktop.security.audit import Audit
from concurrent.futures import ThreadPoolExecutor

def test_shared_identity_and_revocation(tmp_path,monkeypatch):
    monkeypatch.setenv("DASHBOARD_BOOTSTRAP_PASSWORD","test-admin-password")
    a=Accounts(tmp_path);b=Accounts(tmp_path,bootstrap=False)
    a.create("admin","operator","test-operator-password","Operator",["view","reports"])
    token=b.login("operator","test-operator-password")
    assert b.identify(token)["permissions"]==["reports","view"]
    a.edit("admin","operator","","Operator",["view"])
    assert b.identify(token) is None
    token=b.login("operator","test-operator-password")
    assert b.identify(token)["permissions"]==["view"]
    a.delete("admin","operator")
    assert b.identify(token) is None

def test_concurrent_account_writers(tmp_path,monkeypatch):
    monkeypatch.setenv("DASHBOARD_BOOTSTRAP_PASSWORD","test-admin-password")
    a=Accounts(tmp_path);b=Accounts(tmp_path,bootstrap=False)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(x.create,"admin",n,"test-operator-password","Operator",["view"]) for x,n in [(a,"one"),(b,"two")]]
        for future in futures:future.result()
    assert {x["name"] for x in a.list()}=={"admin","one","two"}

def test_shared_audit(tmp_path):
    a=Audit(tmp_path);b=Audit(tmp_path)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda n:(a if n%2 else b).add("admin","event",n),range(30)))
    assert len(a.tail())==30
