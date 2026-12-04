import sqlite3
import pytest
from desktop.storage import open_storage
from desktop.storage.connection import load,stage,activate,connection_url,describe

def test_configuration_staged_and_activated(tmp_path,monkeypatch):
    monkeypatch.delenv("DASHBOARD_DB_BACKEND",raising=False)
    assert load(tmp_path)["backend"]=="sqlite"
    candidate={"backend":"mysql","rollover_mb":512}
    stage(tmp_path,candidate)
    assert load(tmp_path)["backend"]=="sqlite"
    assert load(tmp_path,pending=True)==candidate
    activate(tmp_path,candidate)
    assert load(tmp_path)==candidate
    assert load(tmp_path,pending=True) is None

def test_read_only_sqlite_repository(tmp_path):
    p=tmp_path/"sim.sqlite";writer=open_storage(p,"sqlite")
    try:
        row=writer.register("one","001","P","M");writer.report("report",row["id"],{"speed":1})
        reader=open_storage(p,"sqlite",read_only=True)
        try:
            assert reader.history()[0]["id"]==row["id"]
            assert reader.detail(row["id"])["report"]==[{"speed":1}]
            assert not hasattr(reader,"register")
            with pytest.raises(sqlite3.OperationalError):reader._store.db.execute("DELETE FROM master")
        finally:reader.close()
    finally:writer.close()
    missing=tmp_path/"missing.sqlite"
    with pytest.raises(sqlite3.OperationalError):open_storage(missing,"sqlite",read_only=True)
    assert not missing.exists()

def test_remote_reader_is_separate_and_same_target(monkeypatch):
    monkeypatch.setenv("DASHBOARD_DATABASE_URL","mysql+pymysql://writer:secret@localhost/master")
    monkeypatch.setenv("DASHBOARD_REPORT_DATABASE_URL","mysql+pymysql://reader:secret2@localhost:3306/master")
    assert connection_url("mysql",read_only=True).username=="reader"
    assert "secret" not in str(describe({"backend":"mysql","rollover_mb":1024}))
    monkeypatch.setenv("DASHBOARD_REPORT_DATABASE_URL","mysql+pymysql://writer:x@localhost/master")
    with pytest.raises(ValueError,match="distinct"):connection_url("mysql",read_only=True)
    monkeypatch.setenv("DASHBOARD_REPORT_DATABASE_URL","mysql+pymysql://reader:x@localhost/other")
    with pytest.raises(ValueError,match="target"):connection_url("mysql",read_only=True)
