import json
import pytest
from desktop.storage.store import Store
from desktop.storage.relational import RelationalStore
from desktop.recording.fault_history import capture_context,date_bounds,history_row

@pytest.mark.parametrize("remote",[False,True])
def test_fault_history_storage(tmp_path,remote):
    s=RelationalStore("sqlite:///"+str(tmp_path/"remote.sqlite")) if remote else Store(tmp_path/"local.sqlite")
    try:
        catalog={"12":{"name":"Original name","cause":"Cause","remedy":"Remedy"}}
        snapshot=capture_context({"sequence_on":True},12,catalog,{"serial":"SN01","operator":"A"},None,"B")
        s.fault(12,snapshot);s.fault(13,{})
        rows=s.fault_history(limit=10)
        assert len(rows)==2
        recorded=history_row(next(r for r in rows if r["fault_id"]==12),{"12":{"name":"Changed"}})
        assert recorded["name"]=="Original name"
        assert recorded["general"]["serial"]=="SN01"
        assert recorded["general"]["operator"]=="A"
        assert recorded["general"]["shift"]=="B"
        legacy=history_row(next(r for r in rows if r["fault_id"]==13),{"13":{"name":"Legacy"}})
        assert legacy["name"]=="Legacy"
        assert legacy["general"]["operator"] is None
        assert len(s.fault_history(limit=1,offset=1))==1
        assert s.fault_history(start="9999-01-01")==[]
    finally:s.close()

def test_ist_date_bounds():
    assert date_bounds("2026-12-10","2026-12-10")==("2026-12-09T18:30:00+00:00","2026-12-10T18:30:00+00:00")
    with pytest.raises(ValueError):date_bounds("2026-12-11","2026-12-10")

@pytest.mark.parametrize("remote",[False,True])
def test_fault_lifecycle_and_analysis(tmp_path,remote):
    from desktop.recording.fault_history import summarize_faults
    store=RelationalStore("sqlite:///"+str(tmp_path/"remote.sqlite")) if remote else Store(tmp_path/"local.sqlite")
    try:
        a="2026-12-10T01:00:00+00:00";b="2026-12-10T01:02:00+00:00";c="2026-12-10T01:03:00+00:00"
        store.sync_faults("machine",{1:{},2:{}},a)
        store.sync_faults("machine",{1:{},2:{}},a)
        store.sync_faults("machine",{2:{}},b)
        store.sync_faults("machine",{1:{}},c,True)
        store.sync_faults("other",{},c,True)
        rows=[history_row(x,{}) for x in store.fault_history()]
        assert len(rows)==3
        assert sorted(x["duration_s"] for x in rows if x["duration_s"] is not None)==[120,180]
        assert sum(x["uncertain"] for x in rows)==1
        assert sum(x["status"]=="Open / unconfirmed" for x in rows)==1
        stats=summarize_faults(rows)
        assert stats["total"]==3 and stats["timed_count"]==1 and stats["avg_s"]==120
        assert stats["open"]==1 and stats["closed"]==2
    finally:store.close()
