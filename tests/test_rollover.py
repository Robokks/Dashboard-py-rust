from desktop.store import Store
from desktop.storage.rollover import name_for

def test_rollover_year_repeat_and_duplicate(tmp_path):
    year=[2026]
    s=Store(tmp_path/"master.sqlite",rollover_bytes=1,year=lambda:year[0])
    a=s.register("r","001","P","M")
    s.report("1",a["id"],{"v":1})
    s.report("1",a["id"],{"v":9})
    s.report("2",a["id"],{"v":2})
    year[0]=2027
    s.report("3",a["id"],{"v":3})
    d=s.detail(a["id"])
    assert d["report"]==[{"v":1},{"v":2},{"v":3}]
    assert set(d["general"]["performance_databases"])=={name_for(2026,1),name_for(2026,2),name_for(2027,1)}
    s.close()
    s=Store(tmp_path/"master.sqlite")
    assert len(s.detail(a["id"])["report"])==3
    s.close()
