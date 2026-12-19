from datetime import datetime, timezone
from types import SimpleNamespace
import math

from nptdms import TdmsFile
from desktop.recording.critical_log import CriticalRing, telemetry_columns, recover_critical_logs
from desktop.recording.logging_engine import LoggingEngine
from desktop.recording.viewers import manifests, tdms_view


def snapshot(on=True, value=12):
    return {"sequence_on": on, "connected": True, "telegram_start": "D1600",
            "telegram_words": [0, 16256, 99], "telegram_values": {"Position": value, "Array": [1, 2]},
            "fault_start": "D1500", "fault_words": [65535],
            "digital_io": {"DI": [{"name":"Home","address":"X0","value":True,"quality":"good"}],
                           "DO": [{"name":"Clamp","address":"Y0","value":False,"quality":"stale"}]},
            "digital_raw": {"DI":{"X0":True,"X1":False}}, "faults":[]}


def test_complete_snapshot():
    data=telemetry_columns(snapshot())
    assert data["Telegram: Position"]==12
    assert data["Telegram: Array[1]"]==2
    assert data["Telegram raw: D1602"]==99
    assert data["Fault raw: D1500"]==65535
    assert data["DI: Home (X0)"]==1
    assert math.isnan(data["DO: Clamp (Y0)"])
    assert data["DI raw: X1"]==0


def test_yearly_checkpoint_rolling_and_restore(tmp_path):
    path=tmp_path/"2026.tdms"
    ring=CriticalRing(path,10)
    ring.append(100,{"a":1,"b":2})
    ring.append(200,{"a":3,"b":4})
    ring.flush();ring.close()
    ring=CriticalRing(path,10)
    ring.append(3750,{"a":5,"c":6})
    ring.flush()
    with TdmsFile.open(path) as f:
        group=f["Data"]
        assert group["timestamp"][:].tolist()==[200,3750]
        assert group["a"][:].tolist()==[3,5]
        assert math.isnan(group["b"][1])
        assert math.isnan(group["c"][0])
    assert list(tmp_path.glob("*.tdms"))==[path]
    ring.close()


def test_sequence_delay_resume_and_restart(tmp_path):
    wall=datetime(2026,12,19,tzinfo=timezone.utc).timestamp()
    settings=SimpleNamespace(value={"critical":{"enabled":True,"folder":"critical","interval_ms":100,
                  "max_mb":10,"post_sec":5},"regular":{"enabled":False}})
    engine=LoggingEngine(tmp_path,settings)
    try:
        engine.sample((0,wall,snapshot(),None))
        engine.sample((1,wall+1,snapshot(False),None))
        engine.sample((3,wall+3,snapshot(),None))
        assert engine.crit["due"] is None
        engine.sample((4,wall+4,snapshot(False),None))
        engine.sample((8,wall+8,snapshot(False),None))
        assert engine.crit is not None
        engine.sample((9,wall+9,snapshot(False),None))
        assert engine.crit is None
        path=tmp_path/"critical"/"2026.tdms"
        with TdmsFile.open(path) as f:
            assert f["Data"]["timestamp"][:].tolist()==[wall,wall+1,wall+3,wall+4,wall+8]
    finally:engine.close()
    engine=LoggingEngine(tmp_path,settings)
    try:
        engine.sample((10,wall+10,snapshot(),None))
        engine.sample((11,wall+11,snapshot(False),None))
        engine.sample((16,wall+16,snapshot(False),None))
        logs=manifests(tmp_path)
        assert len(logs)==1 and logs[0]["serial"] is None
        assert logs[0]["files"]==["2026.tdms"]
        data=tdms_view(tmp_path,logs[0]["id"],["timestamp","DI: Home (X0)"],0,20)
        assert len(data["rows"])==7 and data["rows"][-1]==[wall+11,1]
    finally:engine.close()

def test_recover_committed_samples_without_last_tdms_flush(tmp_path):
    folder=tmp_path/"critical"
    folder.mkdir()
    path=folder/"2026.tdms"
    ring=CriticalRing(path,10)
    ring.append(100,{"A":1})
    ring.flush()
    ring.append(101,{"A":2})
    # Simulate interruption before the next scheduled TDMS checkpoint.
    ring.close()
    assert recover_critical_logs(tmp_path)[0]["status"]=="recovered"
    with TdmsFile.open(path) as f:
        assert f["Data"]["A"][:].tolist()==[1,2]
    assert recover_critical_logs(tmp_path)==[]


def test_stale_index_removed_after_checkpoint(tmp_path):
    path=tmp_path/"2026.tdms"
    ring=CriticalRing(path,10)
    try:
        ring.append(100,{"A":1});ring.flush()
        index=tmp_path/"2026.tdms_index"
        index.write_bytes(b"stale index from earlier NI Excel import")
        ring.append(101,{"A":2});ring.flush()
        assert not index.exists()
        with TdmsFile.open(path) as f:
            assert f["Data"]["A"][:].tolist()==[1,2]
    finally:ring.close()


def test_recover_corrupt_clean_checkpoint_preserves_original(tmp_path):
    folder=tmp_path/"critical";folder.mkdir()
    path=folder/"2026.tdms"
    ring=CriticalRing(path,10)
    ring.append(100,{"A":1});ring.append(101,{"A":2});ring.flush();ring.close()
    damaged=path.read_bytes()[:-5];path.write_bytes(damaged)
    (folder/"2026.tdms_index").write_bytes(b"stale")
    result=recover_critical_logs(tmp_path)[0]
    assert result["status"]=="recovered"
    assert (folder/result["original_backup"]).read_bytes()==damaged
    assert not (folder/"2026.tdms_index").exists()
    with TdmsFile.open(path) as f:
        assert f["Data"]["A"][:].tolist()==[1,2]
    assert recover_critical_logs(tmp_path)==[]


def test_failed_validation_keeps_previous_checkpoint(tmp_path,monkeypatch):
    import pytest
    from desktop.recording import critical_log
    path=tmp_path/"2026.tdms"
    ring=CriticalRing(path,10)
    try:
        ring.append(100,{"A":1});ring.flush()
        original=path.read_bytes()
        ring.append(101,{"A":2})
        def invalid(*args):raise ValueError("simulated incomplete segment")
        monkeypatch.setattr(critical_log,"validate_checkpoint",invalid)
        with pytest.raises(ValueError):ring.flush()
        assert path.read_bytes()==original
        assert ring._meta("dirty")=="1"
        monkeypatch.undo()
        ring.flush()
        with TdmsFile.open(path) as f:
            assert f["Data"]["A"][:].tolist()==[1,2]
    finally:ring.close()


def test_clean_checkpoint_with_stale_index_only(tmp_path):
    folder=tmp_path/"critical";folder.mkdir()
    path=folder/"2026.tdms"
    ring=CriticalRing(path,10)
    ring.append(100,{"A":1});ring.flush();ring.close()
    original=path.read_bytes()
    index=folder/"2026.tdms_index";index.write_bytes(b"stale")
    assert recover_critical_logs(tmp_path)==[]
    assert not index.exists()
    assert original==path.read_bytes()


def test_recover_same_size_data_corruption(tmp_path):
    folder=tmp_path/"critical";folder.mkdir()
    path=folder/"2026.tdms"
    ring=CriticalRing(path,10)
    ring.append(100,{"A":1});ring.flush();ring.close()
    damaged=bytearray(path.read_bytes());damaged[-1]^=1;path.write_bytes(damaged)
    result=recover_critical_logs(tmp_path)[0]
    assert result["status"]=="recovered"
    assert (folder/result["original_backup"]).read_bytes()==damaged
    with TdmsFile.open(path) as f:
        assert f["Data"]["A"][:].tolist()==[1]


def test_abrupt_process_exit_recovers_committed_samples(tmp_path):
    import subprocess
    import sys
    folder=tmp_path/"critical";folder.mkdir()
    path=folder/"2026.tdms"
    code="""import os,sys
from desktop.recording.critical_log import CriticalRing
ring=CriticalRing(sys.argv[1],10)
ring.append(100,{"A":1})
ring.flush()
ring.append(101,{"A":2})
os._exit(23)
"""
    child=subprocess.run([sys.executable,"-c",code,str(path)],check=False)
    assert child.returncode==23
    assert recover_critical_logs(tmp_path)[0]["status"]=="recovered"
    with TdmsFile.open(path) as f:
        assert f["Data"]["A"][:].tolist()==[1,2]


def test_checkpoint_validation_multiple_segments(tmp_path):
    path=tmp_path/"2026.tdms"
    ring=CriticalRing(path,10)
    try:
        # More than one output segment, all within one hour.
        for i in range(4200):ring.append(100+i/10,{"A":i,"B":-i})
        ring.flush()
        with TdmsFile.open(path) as f:
            assert f["Data"]["A"][:].tolist()==list(range(4200))
            assert f["Data"]["B"][:].tolist()==[-i for i in range(4200)]
    finally:ring.close()
