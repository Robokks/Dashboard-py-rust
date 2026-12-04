from pathlib import Path
import pytest
from desktop.configuration.data_layout import DataLayout, FOLDERS, selected_layout_mode
from desktop.configuration.settings import Settings
from desktop.configuration.download_sources import save_sources,load_sources
from desktop.security.project_lock import ProjectLock

def open_layout(root,mode="auto"):
    root.mkdir(exist_ok=True)
    lock=ProjectLock(root);lock.acquire()
    try:return DataLayout.open(root,mode)
    finally:lock.close()

def test_new_project_and_reopen(tmp_path):
    root=tmp_path/"new"
    layout=open_layout(root)
    assert layout.organized
    assert all(layout.folder(k).is_dir() for k in FOLDERS)
    settings=Settings(layout.folder("settings"));settings.save(settings.value)
    config=layout.folder("downloads")/"download-sources.json"
    save_sources(config,{"DEMO":{"calibration":""}},settings.value["recipes"])
    assert load_sources(config,settings.value["recipes"])=={"DEMO":{"calibration":""}}
    assert open_layout(root).folder("plc")==layout.folder("plc")
    with pytest.raises(ValueError,match="organized"):open_layout(root,"legacy")

def test_legacy_project_never_moved(tmp_path):
    root=tmp_path/"old";root.mkdir()
    old=root/"settings.json";old.write_text("existing")
    legacy=open_layout(root)
    assert not legacy.organized and legacy.folder("database")==root
    assert legacy.folder("backups")==root/"backups"
    assert old.read_text()=="existing"
    with pytest.raises(ValueError,match="Existing project"):open_layout(root,"organized")
    assert not (root/".data-layout-v1").exists()

def test_mixed_layout_refuses_start(tmp_path):
    root=tmp_path/"new";open_layout(root)
    (root/"sim.sqlite").touch()
    with pytest.raises(ValueError,match="Mixed"):open_layout(root)

def test_explicit_legacy_root(tmp_path):
    root=tmp_path/"legacy"
    layout=open_layout(root,"legacy")
    assert not layout.organized and layout.password_file==root/"initial-admin-password.txt"
