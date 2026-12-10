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
