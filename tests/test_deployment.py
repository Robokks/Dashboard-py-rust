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
    for name in ("sim.sqlite","general_performance_1_2026.sqlite"):
        with closing(sqlite3.connect(layout.folder("database")/name)) as db:
            db.execute("CREATE TABLE fault_lifecycle(event_id INTEGER, cleared TEXT)")
            db.execute("INSERT INTO fault_lifecycle VALUES(1,'2026-12-12')");db.commit()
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
    assert Path(settings["popups"][0]["media"]).read_bytes()==b"test image"
    for name in ("sim.sqlite","general_performance_1_2026.sqlite"):
        with closing(sqlite3.connect(out.folder("database")/name)) as db:
            assert db.execute("SELECT * FROM fault_lifecycle").fetchone()==(1,"2026-12-12")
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

def test_remote_requires_native_backup(tmp_path,monkeypatch):
    monkeypatch.setenv("DASHBOARD_DB_BACKEND","mysql")
    project,_=fixture_project(tmp_path,False)
    with pytest.raises(ValueError,match="Remote database"):create_backup(project,tmp_path/"remote.zip","complete",ROOT)
    native=tmp_path/"native";native.mkdir();(native/"master.sql").write_text("-- DBA backup");(native/"performance.sql").write_text("-- DBA backup")
    m=create_backup(project,tmp_path/"remote.zip","database",ROOT,server_backup=native)
    assert m["backend"]=="mysql" and len(m["files"])==2
