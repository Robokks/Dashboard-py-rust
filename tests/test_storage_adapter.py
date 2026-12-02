import pytest
from desktop.storage import open_storage
from desktop.storage.relational import RelationalStore

def exercise(s):
    try:
        a=s.register("req1","0001","P","M")
        assert s.register("req1","0001","P","M")==a
        assert s.register("req2","0001","P","M")["repeat_no"]==1
        s.report("report1",a["id"],{"speed":10})
        s.report("report1",a["id"],{"speed":20})
        assert s.detail(a["id"])["report"]==[{"speed":10}]
        s.end(a["id"])
        assert s.detail(a["id"])["general"]["ended"]
        assert len(s.history())==2
    finally:
        s.close()

def test_native_sqlite(tmp_path):
    exercise(open_storage(tmp_path/"sim.db","sqlite"))

def test_portable_repository(tmp_path):
    exercise(RelationalStore("sqlite:///"+str(tmp_path/"portable.db")))

@pytest.mark.parametrize("backend",["mysql","mssql"])
def test_remote_requires_explicit_connection(tmp_path,monkeypatch,backend):
    monkeypatch.delenv("DASHBOARD_DATABASE_URL",raising=False)
    with pytest.raises(ValueError):
        open_storage(tmp_path/"never.db",backend)
    assert not (tmp_path/"never.db").exists()

def test_driver_mismatch(tmp_path,monkeypatch):
    monkeypatch.setenv("DASHBOARD_DATABASE_URL","mysql+pymysql://localhost/demo")
    with pytest.raises(ValueError):
        open_storage(tmp_path/"never.db","mssql")
