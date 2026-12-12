from datetime import date, timedelta
from pathlib import Path
import csv
import json
import time
import pytest
from desktop.recording.automatic_outputs import AutomaticOutputs,DEFAULT,save_config,validate,archive_regular,ARCHIVE
from desktop.recording.logging_engine import write_samples,CHANNELS
from desktop.recording.viewers import manifests,tdms_view
from desktop.recording.press_reports import timestamp
from desktop.storage import open_storage

def wait(predicate):
    deadline=time.monotonic()+15
    while time.monotonic()<deadline:
        if predicate():return
        time.sleep(.05)
    raise AssertionError("Worker did not complete")

def test_disabled_and_invalid_config(tmp_path):
    with pytest.raises(ValueError):validate({**DEFAULT,"retention_days":0})
    with pytest.raises(ValueError):validate({**DEFAULT,"pdf_root":"relative"})
    worker=AutomaticOutputs(tmp_path,tmp_path,tmp_path,tmp_path,lambda:None,lambda:False,interval=.05)
    try:
        worker.enqueue("a"*32)
        assert not list(worker.jobs.glob("*.json"))
    finally:worker.close()

def test_reports_persist_retry_and_repeat(tmp_path):
    cfg=tmp_path/"cfg";cfg.mkdir()
    logs=tmp_path/"logs";logs.mkdir()
    out=tmp_path/"outputs"
    db=tmp_path/"sim.sqlite"
    store=open_storage(db,"sqlite")
    ids=[]
    try:
        for i in range(2):
            row=store.register("reg"+str(i),"SERIAL001","PART","MODEL","Operator","A")
            store.report("report"+str(i),row["id"],{"report_data":{"lh_press_load":100+i,"overall_result":1}})
            store.end(row["id"]);ids.append(row)
        aborted=store.register("abort","ABORT","P","M");store.end(aborted["id"])
    finally:store.close()
    save_config(cfg,{**DEFAULT,"pdf_enabled":True,"csv_enabled":True,"pdf_root":str(out),"csv_root":str(out)})
    factory=lambda:open_storage(db,"sqlite",read_only=True)
    worker=AutomaticOutputs(cfg,tmp_path,logs,out,factory,lambda:False,interval=.05)
    try:
        for row in ids+[aborted]:worker.enqueue(row["id"])
        assert len(list(worker.jobs.glob("*.json")))==3
        assert not out.exists()
    finally:worker.close()
    worker=AutomaticOutputs(cfg,tmp_path,logs,out,factory,lambda:True,interval=.05)
    try:
        wait(lambda:not list(worker.jobs.glob("*.json")))
        day=timestamp(ids[0]["started"]).strftime("%Y/%m/%d")
        folder=out/"Report"/day
        assert (folder/"SERIAL001.pdf").read_bytes().startswith(b"%PDF")
        assert (folder/"SERIAL001_Repeat_1.pdf").read_bytes().startswith(b"%PDF")
        assert not list(out.rglob("ABORT*.pdf"))
        summary=next((out/"Summary").rglob("*.csv"))
        with summary.open(encoding="utf-8-sig",newline="") as stream:rows=list(csv.DictReader(stream))
        assert len(rows)==2 and {r["Test ID"] for r in rows}=={r["id"] for r in ids}
        assert {r["Overall result"] for r in rows}=={"OK"}
    finally:worker.close()

def test_archive_preserves_files_and_viewer(tmp_path):
    today=date(2026,12,12)
    def recording(day,ident,kind,completed=True):
        folder=tmp_path/kind/str(day.year)/day.isoformat()/ident
        folder.mkdir(parents=True)
        write_samples(folder/"record.tdms",[(1.,*[2.]*len(CHANNELS))])
        if completed:(folder/"manifest.json").write_text(json.dumps({"id":ident,"kind":kind,"files":["record.tdms"],"serial":"ABC","repeat":0}))
        return folder
    old=today-timedelta(days=366)
    ready=recording(old,"a"*32,"regular")
    raw=(ready/"record.tdms").read_bytes()
    new=recording(today,"b"*32,"regular")
    incomplete=recording(old,"c"*32,"regular",False)
    critical=recording(old,"d"*32,"critical")
    moved,errors=archive_regular(tmp_path,365,today)
    assert moved==1 and not errors
    archived=tmp_path/ARCHIVE/str(old.year)/old.isoformat()/ready.name
    assert not ready.exists() and (archived/"record.tdms").read_bytes()==raw
    assert new.exists() and incomplete.exists() and critical.exists()
    assert next(r for r in manifests(tmp_path) if r["id"]==ready.name)["archived"]
    assert tdms_view(tmp_path,ready.name,[],0,1)
    assert archive_regular(tmp_path,365,today)==(0,[])


@pytest.mark.parametrize("change,expected",[
    ({},True),({"bench_status":1},False),({"bench_status":2},False),
    ({"bench_status":3},False),({"bench_status":None},False),
    ({"bench_status":False},False),({"sequence_on":True},False),
    ({"sequence_on":None},False),({"connected":False},False),
    ({"pc_command":6},False),({"pc_command":None},False),
    ({"faults":[205]},False),({"faults":None},False)])
def test_archive_requires_confirmed_idle(change,expected):
    from desktop.recording.automatic_outputs import machine_idle_for_archive
    state={"bench_status":0,"sequence_on":False,"connected":True,"pc_command":0,"faults":[-1,0]}
    state.update(change)
    assert machine_idle_for_archive(state,healthy=True,fault_feedback=True,busy=False,logger_idle=True) is expected

@pytest.mark.parametrize("override",[
    {"healthy":False},{"fault_feedback":False},{"busy":True},{"logger_idle":False}])
def test_archive_rejects_unhealthy_or_busy(override):
    from desktop.recording.automatic_outputs import machine_idle_for_archive
    kwargs={"healthy":True,"fault_feedback":True,"busy":False,"logger_idle":True}
    kwargs.update(override)
    assert not machine_idle_for_archive(
        {"bench_status":0,"sequence_on":False,"connected":True,"pc_command":0,"faults":[-1]},**kwargs)

def test_archive_pauses_and_resumes_on_machine_status(tmp_path):
    cfg=tmp_path/"cfg";cfg.mkdir()
    logs=tmp_path/"logs";logs.mkdir()
    old=date.today()-timedelta(days=400)
    for ident in ("a"*32,"b"*32):
        folder=logs/"regular"/str(old.year)/old.isoformat()/ident
        folder.mkdir(parents=True)
        (folder/"record.tdms").write_bytes(b"record")
        (folder/"manifest.json").write_text(json.dumps({"id":ident,"kind":"regular","files":["record.tdms"]}))
    save_config(cfg,{**DEFAULT,"archive_enabled":True})
    idle=[False]
    worker=AutomaticOutputs(cfg,tmp_path,logs,tmp_path,lambda:None,lambda:True,
                            archive_ready=lambda:idle[0],interval=.05)
    try:
        time.sleep(.2)
        assert len(list(logs.glob("regular/*/*/*/manifest.json")))==2
        idle[0]=True;worker.refresh()
        wait(lambda:len(list(logs.glob("Regular_Archive/*/*/*/manifest.json")))==2)
        assert not list(logs.glob("regular/*/*/*/manifest.json"))
    finally:worker.close()

def test_archive_rechecks_before_move(tmp_path):
    day=date.today()-timedelta(days=400)
    folder=tmp_path/"regular"/str(day.year)/day.isoformat()/("a"*32)
    folder.mkdir(parents=True)
    (folder/"record.tdms").write_bytes(b"record")
    (folder/"manifest.json").write_text(json.dumps({"id":folder.name,"kind":"regular","files":["record.tdms"]}))
    calls=[]
    def stop():
        calls.append(1)
        return len(calls)>=3
    assert archive_regular(tmp_path,365,stop=stop)==(0,[])
    assert folder.exists()
