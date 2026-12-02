from desktop.store import Store
def test_repeat_and_snapshot_idempotency(tmp_path):
    s=Store(tmp_path/"test.sqlite")
    a=s.register("r1","0001","P","M")
    assert s.register("r1","0001","P","M")==a
    assert s.register("r2","0001","P","M")["repeat_no"]==1
    s.report("p1",a["id"],{"speed":12})
    s.report("p1",a["id"],{"speed":99})
    assert s.detail(a["id"])["report"]==[{"speed":12}]
    s.close()
