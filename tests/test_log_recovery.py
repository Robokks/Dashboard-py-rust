import json
from desktop.logging_engine import CHANNELS,write_samples,LoggingEngine
from desktop.logger_journal import RecordingJournal
from desktop.log_recovery import recover_logs,write_manifest
from desktop.viewers import tdms_view
from desktop.settings import Settings

def test_regular_rebuild_from_committed_journal(tmp_path):
    folder=tmp_path/"regular"/"2026"/"2026-12-03"/("a"*32);folder.mkdir(parents=True)
    j=RecordingJournal(folder/"recording.sqlite",CHANNELS,{"test":{"serial":"ABC","repeat_no":1},"kind":"regular"})
    row=(100.,12.,*(float("nan") for _ in CHANNELS[1:]))
    j.append([row]);j.append([(101.,24.,*(0. for _ in CHANNELS[1:]))]);j.close()
    original=folder/"ABC_1.tdms";original.write_bytes(b"interrupted")
    result=recover_logs(tmp_path,CHANNELS,write_samples)
    assert result[0]["status"]=="recovered"
    assert original.read_bytes()==b"interrupted"
    manifest=json.loads((folder/"manifest.json").read_text())
    assert manifest["recovered"] and manifest["serial"]=="ABC"
    assert tdms_view(tmp_path,"a"*32,["speed","torque"],0,20)["rows"]==[[12.,None],[24.,0.]]
    assert recover_logs(tmp_path,CHANNELS,write_samples)==[]

def test_critical_checkpoint_recovery(tmp_path):
    folder=tmp_path/"critical"/"2026"/"2026-12-03"/("b"*32);folder.mkdir(parents=True)
    write_manifest(folder/"recording-state.json",{"kind":"critical","test":{"serial":"B","repeat_no":0},"max_mb":1})
    write_samples(folder/"Critical.tdms",[(100.,*(1. for _ in CHANNELS))])
    e=LoggingEngine(tmp_path,Settings(tmp_path))
    try:
        assert e.status()["recovery"][0]["status"]=="recovered"
        assert tdms_view(tmp_path,"b"*32,["speed"],0,1)["rows"]==[[1.]]
    finally:e.close()
