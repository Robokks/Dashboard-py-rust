from desktop.store import Store

def test_abandoned_test_recovery(tmp_path):
    path=tmp_path/"sim.sqlite"
    s=Store(path)
    abandoned=s.register("old:2","ABC","P","M")
    s.report("old:3",abandoned["id"],{"speed":10})
    completed=s.register("finished:2","XYZ","P","M")
    s.end(completed["id"])
    end=s.detail(completed["id"])["general"]["ended"]
    s.close()
    s=Store(path)
    try:
        assert s.interrupt_open()==1
        assert s.detail(abandoned["id"])["general"]["ended"]
        assert len(s.detail(abandoned["id"])["report"])==1
        assert s.detail(completed["id"])["general"]["ended"]==end
        assert s.interrupt_open()==0
    finally:s.close()
