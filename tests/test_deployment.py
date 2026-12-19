import json
import sqlite3
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from zipfile import ZipFile
import pytest
from desktop.configuration.data_layout import DataLayout
from desktop.configuration.settings import DEFAULTS, Settings
from desktop.configuration.download_sources import save_sources, load_sources
from desktop.configuration.profile import load_profile
from desktop.plc.plc_engineering import DEFAULT, save_connection, load_connection
from desktop.security.project_lock import ProjectLock
from desktop.deployment import create_backup, verify_backup, restore_backup

ROOT=Path(__file__).resolve().parents[1]

def fixture_project(tmp_path,organized):
    project=tmp_path/"dev"/"seal-press-demo";project.mkdir(parents=True)
    layout=DataLayout.open(project,"organized" if organized else "legacy")
    config=deepcopy(DEFAULTS)
    external=tmp_path/"sources";external.mkdir()
    calibration=external/"calibration.xlsx";calibration.write_bytes(b"test calibration file")
    image=external/"popup.png";image.write_bytes(b"test image")
    config["popups"][0]["media"]=str(image)
    Settings(layout.folder("settings")).save(config)
    save_sources(layout.folder("downloads")/"download-sources.json",{"DEMO":{"calibration":str(calibration)}},config["recipes"])
    save_connection(layout.folder("plc")/"plc-connection.json",{**DEFAULT,"engine":"real_slmp","slmp":{"ip":"192.168.0.10","port":5000}})
    from desktop.storage.store import Store
    store=Store(layout.folder("database")/"sim.sqlite",year=lambda:2026)
    try:
        test=store.register("timestamp","QA-001","P","M","Operator","A")
        store.report("report",test["id"],{"load":123.0})
        store.sync_faults("internal",{205:{"name":"Guard"}},"2026-12-12T10:00:00+00:00")
        store.sync_faults("internal",{},"2026-12-12T10:01:00+00:00")
        store.end(test["id"])
    finally:store.close()
    (layout.folder("security")/"accounts.json").write_text('{"test":"hash"}')
    (layout.folder("security")/"initial-admin-password.txt").write_text("not exported")
    (layout.folder("settings")/"sequence-ids.json").write_text('{"steps":{"2":"New sequence"},"interlocks":{"101":"Guard"}}')
    recording=layout.folder("logs")/"regular";recording.mkdir(exist_ok=True)
    (recording/"sample.tdms").write_bytes(b"TDMS test bytes")
    return project,layout

@pytest.mark.parametrize("organized",[False,True])
def test_complete_restore_remaps_files_and_retains_history(tmp_path,monkeypatch,organized):
    monkeypatch.setenv("DASHBOARD_DB_BACKEND","sqlite")
    monkeypatch.delenv("DASHBOARD_PROFILE_DIR",raising=False)
    project,layout=fixture_project(tmp_path,organized)
    package=tmp_path/"deployment.zip"
    m=create_backup(project,package,"complete",ROOT)
    assert m==verify_backup(package) and len(m["references"])==2
    with ZipFile(package) as z:assert not any("initial-admin-password" in n for n in z.namelist())
    dest=tmp_path/"production";dest.mkdir()
    restored,_=restore_backup(package,dest)
    out=DataLayout(restored,organized)
    assert load_connection(out.folder("plc")/"plc-connection.json")["engine"]=="internal"
    assert json.loads((restored/"commissioning"/"plc-connection.original.json").read_text())["engine"]=="real_slmp"
    settings=Settings(out.folder("settings")).value
    sources=load_sources(out.folder("downloads")/"download-sources.json",settings["recipes"])
    assert Path(sources["DEMO"]["calibration"]).read_bytes()==b"test calibration file"
    media=next(item["path"] for item in settings["popups"][0]["content"] if item["type"]=="image")
    assert Path(media).read_bytes()==b"test image"
    with closing(sqlite3.connect(out.folder("database")/"sim.sqlite")) as db:
        assert db.execute("SELECT fault_id,cleared FROM fault_lifecycle").fetchone()==(205,"2026-12-12T10:01:00+00:00")
    with closing(sqlite3.connect(out.folder("database")/"general_performance_1_2026.sqlite")) as db:
        assert json.loads(db.execute("SELECT payload FROM report").fetchone()[0])=={"load":123.0}
    assert (restored/"engineering_exports"/"Sequence_Interlock_IDs.xlsx").exists()
    assert (restored/"engineering_exports"/"Simulator_PLC_Map.xlsx").exists()
    assert (out.folder("logs")/"regular"/"sample.tdms").exists()
    monkeypatch.setenv("DASHBOARD_DATA",str(dest))
    assert load_profile(ROOT)["steps"]["2"]=="New sequence"
    with pytest.raises(FileExistsError):restore_backup(package,dest)

def test_configuration_database_and_offline_lock(tmp_path,monkeypatch):
    monkeypatch.setenv("DASHBOARD_DB_BACKEND","sqlite")
    project,layout=fixture_project(tmp_path,True)
    lock=ProjectLock(project);lock.acquire()
    try:
        with pytest.raises(RuntimeError):create_backup(project,tmp_path/"locked.zip","complete",ROOT)
    finally:lock.close()
    m=create_backup(project,tmp_path/"config.zip","configuration",ROOT)
    assert not any(n.endswith(".sqlite") or n.endswith(".tdms") for n in m["files"])
    m=create_backup(project,tmp_path/"db.zip","database",ROOT)
    assert all(n.endswith(".sqlite") for n in m["files"])
    (tmp_path/"sources"/"calibration.xlsx").unlink()
    with pytest.raises(ValueError):create_backup(project,tmp_path/"missing.zip","complete",ROOT)
    assert not (tmp_path/"missing.zip").exists()

def test_checksum_and_path_tampering_rejected(tmp_path,monkeypatch):
    monkeypatch.setenv("DASHBOARD_DB_BACKEND","sqlite")
    project,_=fixture_project(tmp_path,False)
    package=tmp_path/"good.zip";create_backup(project,package,"complete",ROOT)
    with ZipFile(package) as src,ZipFile(tmp_path/"bad.zip","w") as dst:
        for name in src.namelist():
            data=src.read(name)
            if name.endswith("accounts.json"):data=b"tampered"
            dst.writestr(name,data)
    with pytest.raises(ValueError):verify_backup(tmp_path/"bad.zip")
    with ZipFile(tmp_path/"escape.zip","w") as dst:dst.writestr("../escape.txt","bad");dst.writestr("manifest.json","{}")
    with pytest.raises(ValueError):verify_backup(tmp_path/"escape.zip")

def test_missing_performance_shard_blocks_backup(tmp_path,monkeypatch):
    monkeypatch.setenv("DASHBOARD_DB_BACKEND","sqlite")
    project,layout=fixture_project(tmp_path,True)
    (layout.folder("database")/"general_performance_1_2026.sqlite").unlink()
    with pytest.raises(ValueError):create_backup(project,tmp_path/"broken.zip","complete",ROOT)
    assert not (tmp_path/"broken.zip").exists()

def test_remote_requires_native_backup(tmp_path,monkeypatch):
    monkeypatch.setenv("DASHBOARD_DB_BACKEND","mysql")
    project,_=fixture_project(tmp_path,False)
    with pytest.raises(ValueError,match="Remote database"):create_backup(project,tmp_path/"remote.zip","complete",ROOT)
    native=tmp_path/"native";native.mkdir();(native/"master.sql").write_text("-- DBA backup");(native/"performance.sql").write_text("-- DBA backup")
    m=create_backup(project,tmp_path/"remote.zip","database",ROOT,server_backup=native)
    assert m["backend"]=="mysql" and len(m["files"])==2

def test_cancelled_backup_never_publishes(tmp_path,monkeypatch):
    monkeypatch.setenv("DASHBOARD_DB_BACKEND","sqlite")
    project,_=fixture_project(tmp_path,True)
    path=tmp_path/"cancel.zip"
    def cancel(message):
        if message.startswith("Backing up"):raise InterruptedError("cancel")
    with pytest.raises(InterruptedError):
        create_backup(project,path,"complete",ROOT,progress=cancel)
    assert not path.exists()
    assert not list(tmp_path.glob("*.pending"))

def test_configuration_does_not_scan_prior_archives(tmp_path,monkeypatch):
    monkeypatch.setenv("DASHBOARD_DB_BACKEND","sqlite")
    project,layout=fixture_project(tmp_path,True)
    old=layout.folder("backups")/"old";old.mkdir()
    (old/"large.zip").write_bytes(b"old backup")
    seen=[]
    create_backup(project,tmp_path/"new.zip","configuration",ROOT,progress=seen.append)
    assert not any("Scanning:" in line and "backups" in line for line in seen)
