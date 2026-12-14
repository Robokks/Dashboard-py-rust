"""Copy, verify and relocate the whole physical Windows installation.
The old path becomes a directory junction, retaining existing shortcuts and registry paths.
Project data roots are never moved or modified.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

DEFAULT_DESTINATION=r"D:\TESTING MODULES\Dashboard"

def is_link(p):
    return p.is_symlink() or (hasattr(p,"is_junction") and p.is_junction())

def fingerprint(root):
    if is_link(root):raise ValueError("Select the physical installation directory")
    result={}
    for p in root.rglob("*"):
        if is_link(p):raise ValueError("Linked installation content: "+str(p))
        if p.is_file():
            with p.open("rb") as stream:
                result[p.relative_to(root).as_posix()]=hashlib.file_digest(stream,"sha256").hexdigest()
    return result

def overlaps(a,b):
    return a==b or a.is_relative_to(b) or b.is_relative_to(a)

def project_roots():
    result=[Path.home()/".dashboard-sim",Path.home()/".dashboard-demo"]
    if os.environ.get("DASHBOARD_DATA"):result.append(Path(os.environ["DASHBOARD_DATA"]))
    if os.name=="nt":
        import winreg
        for hive,key in ((winreg.HKEY_CURRENT_USER,r"Environment"),(winreg.HKEY_LOCAL_MACHINE,r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
            try:
                with winreg.OpenKey(hive,key) as reg:
                    v,_=winreg.QueryValueEx(reg,"DASHBOARD_DATA")
                    if v:result.append(Path(os.path.expandvars(v)))
            except OSError:pass
    return [p.resolve() for p in result]

def junction(path,target):
    env={**os.environ,"DASHBOARD_MOVE_LINK":str(path),"DASHBOARD_MOVE_TARGET":str(target)}
    subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",
                    "$ErrorActionPreference='Stop'; New-Item -ItemType Junction -Path $env:DASHBOARD_MOVE_LINK -Target $env:DASHBOARD_MOVE_TARGET | Out-Null"],
                   env=env,check=True,capture_output=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if not is_link(path) or path.resolve()!=target.resolve():raise RuntimeError("Directory junction verification failed")

def publish_json(path,value):
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(value),encoding="utf8")
    os.replace(temp,path)

def relocate(root,destination,*,fail_before_alias=False):
    """Caller holds all application mutexes; source must already be patch-qualified."""
    if os.name!="nt":raise RuntimeError("Relocation requires Windows")
    root=root.absolute();destination=destination.absolute()
    if is_link(root):
        if root.resolve()==destination.resolve() and (destination/"Dashboard.exe").is_file():
            return {"relocated":True,"destination":str(destination),"alias":str(root),"status":"already relocated"}
        raise ValueError("Installation already uses a different junction")
    if not root.is_dir() or not (root/"Dashboard.exe").is_file():raise ValueError("Select Dashboard installation")
    if root.resolve()==destination.resolve():return {"relocated":False,"destination":str(root),"status":"already in destination"}
    if overlaps(root.resolve(),destination.resolve()):raise ValueError("Source and destination must be separate directories")
    for data in project_roots():
        if overlaps(root.resolve(),data) or overlaps(destination.resolve(),data):
            raise ValueError("Application folder overlaps project data: "+str(data))
    if destination.exists() or is_link(destination):raise ValueError("Destination exists. Choose a new folder; no overwrite.")
    if any(p.name in (".data-layout-v1","sim.sqlite","master.sqlite",".dashboard-sim") for p in root.rglob("*")):
        raise ValueError("Project data found inside installation. Relocation refused.")
    if not destination.anchor or not Path(destination.anchor).is_dir():raise ValueError("Destination drive unavailable")
    destination.parent.mkdir(parents=True,exist_ok=True)
    if any(is_link(p) for p in (destination.parent,*destination.parent.parents)):
        raise ValueError("Linked destination parents are not supported")
    expected=fingerprint(root)
    size=sum((root/k).stat().st_size for k in expected)
    if shutil.disk_usage(destination.parent).free<size+64*1024*1024:raise OSError("Insufficient free space on destination drive")
    backup=root.with_name(root.name+".relocation-backup")
    journal=root.with_name(root.name+".relocation.json")
    if backup.exists() or is_link(backup) or journal.exists():
        raise ValueError("Existing relocation recovery files require review: "+str(backup))
    staging=Path(tempfile.mkdtemp(prefix=".dashboard-relocation-",dir=destination.parent))
    source_renamed=dest_published=False
    def record(phase):
        publish_json(journal,{"source":str(root),"destination":str(destination),"backup":str(backup),"phase":phase})
    try:
        shutil.copytree(root,staging,dirs_exist_ok=True)
        if fingerprint(staging)!=expected:raise RuntimeError("Copied installation checksum mismatch")
        record("prepared")
        staging.rename(destination);dest_published=True
        root.rename(backup);source_renamed=True
        record("alias_pending")
        if fail_before_alias:raise RuntimeError("Injected relocation failure")
        junction(root,destination)
        if fingerprint(destination)!=expected or not (root/"Dashboard.exe").is_file():
            raise RuntimeError("Relocated installation verification failed")
        record("complete")
    except Exception:
        if source_renamed:
            if is_link(root):root.rmdir()
            if not root.exists():backup.rename(root)
            else:raise RuntimeError("Relocation recovery required; original retained at "+str(backup))
        if dest_published and destination.exists():shutil.rmtree(destination)
        journal.unlink(missing_ok=True)
        raise
    finally:
        if staging.exists():shutil.rmtree(staging)
    warning=None
    # Keep originals until the verified copy and compatibility alias are published.
    try:shutil.rmtree(backup);journal.unlink(missing_ok=True)
    except OSError:warning="Relocation succeeded; review retained backup at "+str(backup)
    return {"relocated":True,"destination":str(destination),"alias":str(root),"warning":warning,"status":"relocated"}
