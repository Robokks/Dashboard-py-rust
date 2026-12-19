import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import zipfile

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("dashboard_patch_package",ROOT/"packaging/patch_package.py")
patch=importlib.util.module_from_spec(spec)
spec.loader.exec_module(patch)

def fixture(root):
    for app in patch.APPS:
        folder=root if app=="Dashboard" else root/app
        (folder/"_internal").mkdir(parents=True)
        (folder/(app+".exe")).write_bytes(b"original executable "+app.encode())
        (folder/"_internal"/"runtime.dll").write_bytes(b"shared runtime")
    (root/"data").mkdir()
    (root/"data"/"production.sqlite").write_bytes(b"user data")

def test_changed_files_only(tmp_path):
    old=tmp_path/"old";new=tmp_path/"new";fixture(old);shutil.copytree(old,new)
    (new/"Dashboard.exe").write_bytes(b"new executable")
    (new/"_internal"/"new.dll").write_bytes(b"new dependency")
    (new/"data"/"production.sqlite").write_bytes(b"never include operational data")
    out=tmp_path/"patch.zip"
    changed,removed,size=patch.create(old,new,out)
    assert (changed,removed)==(2,0) and size>0
    with zipfile.ZipFile(out) as z:
        m=json.loads(z.read("manifest.json"))
        assert set(z.namelist())=={"manifest.json","payload/Dashboard.exe","payload/_internal/new.dll"}
        assert len(m["base"])==8 and len(m["target"])==9
        assert all("production.sqlite" not in x["path"] for x in m["base"])
    assert (old/"data"/"production.sqlite").read_bytes()==b"user data"
    if os.name=="nt":
        # Test real Windows PowerShell on mock package files, never on an installed rig.
        env={**os.environ,"LOCALAPPDATA":str(tmp_path/"appdata")}
        cmd=["powershell.exe","-NoProfile","-ExecutionPolicy","Bypass","-File",str(ROOT/"packaging/apply_patch.ps1"),"-Patch",str(out),"-Target",str(old)]
        result=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=120)
        assert result.returncode==0,result.stdout+result.stderr
        assert (old/"Dashboard.exe").read_bytes()==b"new executable"
        assert (old/"_internal"/"new.dll").read_bytes()==b"new dependency"
        assert (old/"data"/"production.sqlite").read_bytes()==b"user data"
        assert list((tmp_path/"appdata"/"Dynaspede/PatchBackups").glob("*/Dashboard.exe"))
        again=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=120)
        assert again.returncode!=0 and "mismatch" in again.stdout.lower()

def test_refuses_removals_and_invalid_paths(tmp_path):
    old=tmp_path/"old";new=tmp_path/"new";fixture(old);shutil.copytree(old,new)
    (new/"_internal"/"runtime.dll").unlink()
    try:patch.create(old,new,tmp_path/"remove.zip")
    except ValueError as e:assert "no-deletion" in str(e)
    else:raise AssertionError("Deletion patch accepted")
    assert not (tmp_path/"remove.zip").exists()
    for name in ("../Dashboard.exe","_internal/../outside","data/report.csv","_internal/evil:stream","_internal/CON.txt","_internal/dir./a"):
        assert not patch.valid_path(name)

def test_install_new_standalone_updater(tmp_path):
    old=tmp_path/"old";new=tmp_path/"new";fixture(old);shutil.copytree(old,new)
    folder=new/"SoftwareUpdater"
    (folder/"_internal").mkdir(parents=True)
    (folder/"SoftwareUpdater.exe").write_bytes(b"updater")
    (folder/"_internal/runtime.dll").write_bytes(b"runtime")
    out=tmp_path/"patch.zip"
    assert patch.create(old,new,out)[:2]==(2,0)
    with zipfile.ZipFile(out) as z:
        assert set(z.namelist())=={"manifest.json","payload/SoftwareUpdater/SoftwareUpdater.exe","payload/SoftwareUpdater/_internal/runtime.dll"}
