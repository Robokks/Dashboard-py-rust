from datetime import datetime,timezone
from copy import deepcopy
import pytest
from desktop.configuration.shifts import ShiftSchedule,DEFAULT,IST,current,validate

@pytest.mark.parametrize("hour,minute,expected",[(5,59,"C"),(6,0,"A"),(13,59,"A"),(14,0,"B"),(21,59,"B"),(22,0,"C"),(0,0,"C")])
def test_shift_boundaries(hour,minute,expected):
    assert current(DEFAULT,datetime(2026,12,5,hour,minute,tzinfo=IST))==expected

def test_utc_and_persistence(tmp_path):
    s=ShiftSchedule(tmp_path)
    assert current(s.rows,datetime(2026,12,5,0,30,tzinfo=timezone.utc))=="A"
    rows=[{"name":"Day","start":"08:00","end":"20:00"},{"name":"Night","start":"20:00","end":"08:00"}]
    s.save(rows)
    assert ShiftSchedule(tmp_path).rows==rows
    assert current(rows,datetime(2026,12,5,1,0,tzinfo=IST))=="Night"

def test_overlap_and_gap(tmp_path):
    s=ShiftSchedule(tmp_path)
    rows=deepcopy(DEFAULT);rows[0]["end"]="15:00"
    with pytest.raises(ValueError,match="Overlapping"):s.save(rows)
    assert s.rows==DEFAULT and not s.path.exists()
    assert current([{"name":"Day","start":"08:00","end":"17:00"}],datetime(2026,12,5,20,0,tzinfo=IST))=="UNASSIGNED"


def test_operator_roster_and_session(tmp_path):
    from desktop.configuration.operators import OperatorRoster,OperatorSessions
    r=OperatorRoster(tmp_path)
    assert r.list()==[]
    entries=[{"id":"0001","name":"Demo operator 1"},{"id":"0002","name":"Demo operator 2"}]
    assert r.save(entries)==entries
    assert OperatorRoster(tmp_path).get("0001")==entries[0]
    with pytest.raises(ValueError):r.save([entries[0],{"id":"0001","name":"Duplicate"}])
    with pytest.raises(ValueError):r.save([{"id":"","name":"Missing"}])
    assert r.list()==entries
    sessions=OperatorSessions()
    assert sessions.select("a",entries[0])==entries[0]
    assert sessions.select("a",entries[1]) is None
    r.save([])
    assert sessions.get("a")==entries[0]
    sessions.discard("a")
    assert sessions.get("a") is None
