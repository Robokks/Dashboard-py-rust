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


@pytest.mark.parametrize("adapter",["sqlite","sqlalchemy"])
def test_report_search_injection_values_are_literal(tmp_path,adapter):
    from desktop.recording import press_reports as p
    store=open_storage(tmp_path/"injection.sqlite","sqlite") if adapter=="sqlite" else RelationalStore("sqlite:///"+str(tmp_path/"injection-relational.sqlite"))
    try:
        row=store.register("req-safe","SERIAL-001","P","M","O'Brien","A")
        store.report("result-safe",row["id"],{"report_sources":{"overall_result":"OK"}})
        store.end(row["id"])
        # Each payload targets a local temporary fixture only.
        probes=["' OR '1'='1","x' OR 1=1 --","x'; SELECT * FROM master; --","x' UNION SELECT NULL --","%","_","\" OR \"1\"=\"1"]
        for field in ("serial","model","shift","operator"):
            for probe in probes:
                assert p.query(store,{field:probe})==[]
                assert p.query(store,{"include_"+field:[probe]})==[]
                assert [r["id"] for r in p.query(store,{"exclude_"+field:[probe]})]==[row["id"]]
        for probe in probes:assert store.detail(probe) is None
        assert len(store.history())==1
        assert p.query(store,{"operator":"O'Brien"})[0]["id"]==row["id"]
        assert store.detail(row["id"])["report"]==[{"report_sources":{"overall_result":"OK"}}]
    finally:store.close()


def test_report_statement_binds_parameters_for_remote_dialects(tmp_path):
    from sqlalchemy.dialects import mysql,mssql
    store=RelationalStore("sqlite:///"+str(tmp_path/"dialects.sqlite"))
    try:
        probe="x' OR 1=1 --"
        statement=store.report_statement({"serial":probe,"model":probe,"shift":probe,"operator":probe})
        for dialect in (mysql.dialect(),mssql.dialect()):
            compiled=statement.compile(dialect=dialect)
            assert probe not in str(compiled)
            assert list(compiled.params.values()).count(probe.lower())==4
    finally:store.close()
