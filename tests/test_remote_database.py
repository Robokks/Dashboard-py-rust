"""Dedicated disposable server integration; skip in ordinary local/Windows CI."""
import os
import time
import pytest
from sqlalchemy import create_engine,text
from desktop.storage.relational import RelationalStore
from desktop.storage.backup import backup_relational,verify_archive

@pytest.mark.parametrize("backend",["mysql","mssql"])
def test_remote_rollover_and_verified_backup(tmp_path,backend):
    url=os.getenv("DASHBOARD_TEST_"+backend.upper())
    if not url:pytest.skip("Dedicated server not configured")
    # Test workflow provisions this database; do not use a real project URL.
    engine=create_engine(url,pool_pre_ping=True,hide_parameters=True)
    for _ in range(60):
        try:
            with engine.connect() as c:c.execute(text("SELECT 1"))
            break
        except Exception:time.sleep(2)
    else:pytest.fail("Dedicated database unavailable")
    engine.dispose()
    store=RelationalStore(url)
    try:
        store.rollover.limit=1;store.rollover.year=lambda:2098
        master=store.register("req","CI-001","P","M","ci","A")
        assert store.register("req","CI-001","P","M","ci","A")==master
        assert store.register("req2","CI-001","P","M")["repeat_no"]==1
        store.report("report1",master["id"],{"speed":100})
        store.report("report1",master["id"],{"speed":200})
        store.report("report2",master["id"],{"speed":300})
        store.fault(205,{"speed":0})
        result=store.detail(master["id"])
        assert result["report"]==[{"speed":100},{"speed":300}]
        assert len(result["general"]["performance_databases"])==2
        # Probe the actual disposable MySQL/SQL Server adapters, including
        # the rollover lookup. These are SELECT tests, not destructive writes.
        from desktop.recording import press_reports as reports
        for probe in ("' OR '1'='1","x' OR 1=1 --","x' UNION SELECT NULL --","%","_"):
            for field in ("serial","model","shift","operator"):
                assert reports.query(store,{field:probe})==[]
                assert reports.query(store,{"include_"+field:[probe]})==[]
            assert store.detail(probe) is None
        assert len(reports.query(store,{"serial":"CI-001"}))==2
        assert store.detail(master["id"])["report"]==result["report"]

        archive=tmp_path/backup_relational(store,tmp_path)
        assert verify_archive(archive)=={"master":2,"legacy_report":0,"fault":1,"gp_reference":2,"gp_report":2}
    finally:store.close()
