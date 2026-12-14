"""V0.9.0 exact-build delta updater with optional full application relocation."""
import argparse
from contextlib import contextmanager
import ctypes
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
from zipfile import ZipFile

def digest(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def link(path):
    return path.is_symlink() or (hasattr(path,"is_junction") and path.is_junction())

def safe(root,name):
    p=PurePosixPath(name)
    if str(p)!=name or "\\" in name or ":" in name or any(x in ("..",".") for x in p.parts):
        raise ValueError("Invalid patch path")
    if name!="Dashboard.exe" and (len(p.parts)<2 or p.parts[0]!="_internal"):
        raise ValueError("Patch outside application files")
    target=root
    for part in p.parts:
        target=target/part
        if link(target):raise ValueError("Linked application path is not supported")
    return target

def inventory(root):
    if link(root) or not (root/"Dashboard.exe").is_file() or not (root/"_internal").is_dir():
        raise ValueError("Choose the existing V0.9.0 Dashboard installation folder")
    if link(root/"_internal"):raise ValueError("Linked application folder is not supported")
    paths=[root/"Dashboard.exe",*(root/"_internal").rglob("*")]
    result={}
    for p in paths:
        if link(p):raise ValueError("Linked application path is not supported")
        if p.is_file():
            name=p.relative_to(root).as_posix()
            result[name]=digest(safe(root,name))
    return result

@contextmanager
def closed_apps():
    if os.name!="nt":
        yield;return
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    kernel.CreateMutexW.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_wchar_p]
    kernel.CreateMutexW.restype=ctypes.c_void_p
    kernel.CloseHandle.argtypes=[ctypes.c_void_p]
    handles=[]
    try:
        for name in ("DynaspedeDashboardSimulator","Dynaspede_report_viewer","Dynaspede_data_viewer","Dynaspede_user_manager","Dynaspede_backup_restore"):
            h=kernel.CreateMutexW(None,0,"Local\\"+name)
            error=ctypes.get_last_error()
            if not h:raise OSError("Could not check application state")
            handles.append(h)
            if error==183:raise RuntimeError("Close Dashboard and all its tools before applying the patch.")
        yield
    finally:
        for h in handles:kernel.CloseHandle(h)

def copy(src,dst):
    dst.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(src,dst)

def atomic_json(path,value):
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(value),encoding="utf8")
    os.replace(temp,path)

def restore(root,work,manifest):
    # Backup is complete before any replacement. Rerun can retry interrupted rollback.
    for c in manifest["changes"]:
        p=safe(root,c["path"])
        if c["old"] is None:
            if p.exists():p.unlink()
        else:
            old=work/"old"/c["path"]
            if not old.is_file() or digest(old)!=c["old"]:
                raise RuntimeError("Rollback backup missing: "+c["path"])
            temp=work/"restore"/c["path"]
            copy(old,temp);p.parent.mkdir(parents=True,exist_ok=True);os.replace(temp,p)
    if inventory(root)!=manifest["before"]:raise RuntimeError("Rollback checksum verification failed")

def apply(root,archive,*,fault_after=None):
    root=root.absolute()
    work=root/".dashboard-patch-213-220"
    if link(work):raise ValueError("Invalid patch recovery folder")
    with closed_apps(),ZipFile(archive) as z:
        m=json.loads(z.read("manifest.json"))
        if (m["version"],m["baseline_build"],m["target_build"])!=("0.9.0",213,220):
            raise ValueError("Unsupported patch")
        expected=[{"path":p,"old":m["before"].get(p),"new":m["after"].get(p)} for p in sorted(m["before"].keys()|m["after"].keys()) if m["before"].get(p)!=m["after"].get(p)]
        if m["changes"]!=expected:raise ValueError("Invalid manifest")
        for p in m["before"].keys()|m["after"].keys():safe(root,p)
        if work.exists():
            journal=work/"journal.json"
            if not journal.is_file():raise RuntimeError("Incomplete staging folder; inspect "+str(work))
            state=json.loads(journal.read_text(encoding="utf8"))
            if state.get("phase")=="applying":restore(root,work,m)
            elif state.get("phase") not in ("prepared","complete"):raise RuntimeError("Unknown recovery state")
            shutil.rmtree(work)
        current=inventory(root)
        if current==m["after"]:return {"ok":True,"status":"already updated"}
        if current!=m["before"]:raise ValueError("Installed files do not match approved build #213. Patch not applied.")
        work.mkdir()
        atomic_json(work/"journal.json",{"phase":"prepared"})
        try:
            for c in m["changes"]:
                p=safe(root,c["path"])
                if c["old"]:copy(p,work/"old"/c["path"])
                if c["new"]:
                    dst=work/"new"/c["path"];dst.parent.mkdir(parents=True,exist_ok=True)
                    with z.open("payload/"+c["path"]) as src,dst.open("xb") as out:shutil.copyfileobj(src,out)
                    if digest(dst)!=c["new"]:raise ValueError("Patch payload checksum mismatch")
            atomic_json(work/"journal.json",{"phase":"applying"})
        except Exception:
            shutil.rmtree(work);raise
        try:
            for i,c in enumerate(m["changes"]):
                p=safe(root,c["path"])
                if c["new"]:
                    p.parent.mkdir(parents=True,exist_ok=True)
                    os.replace(work/"new"/c["path"],p)
                else:p.unlink()
                if fault_after is not None and i==fault_after:raise RuntimeError("Injected test failure")
            if inventory(root)!=m["after"]:raise RuntimeError("Updated application checksum mismatch")
            atomic_json(work/"journal.json",{"phase":"complete"})
        except Exception:
            restore(root,work,m);shutil.rmtree(work);raise
        shutil.rmtree(work)
        return {"ok":True,"status":"updated","changed_files":len(m["changes"])}

def update(root,archive,destination=None):
    from relocate import relocate
    root=root.absolute()
    physical=root.resolve() if link(root) else root
    result=apply(physical,archive)
    if destination is not None:
        with closed_apps():
            result.update(relocate(root,destination))
    return result

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--apply");p.add_argument("--result");p.add_argument("--relocate")
    a=p.parse_args()
    archive=Path(getattr(sys,"_MEIPASS",Path(__file__).parent))/"patch.zip"
    if a.apply:
        try:result=update(Path(a.apply),archive,Path(a.relocate) if a.relocate else None)
        except Exception as exc:result={"ok":False,"error":str(exc)}
        if a.result:Path(a.result).write_text(json.dumps(result),encoding="utf8")
        return 0 if result["ok"] else 1
    import tkinter as tk
    from tkinter import filedialog,messagebox
    root=tk.Tk();root.withdraw()
    default=Path(os.environ.get("LOCALAPPDATA","."))/"Programs"/"Dynaspede"/"DashboardSimulator"
    folder=filedialog.askdirectory(title="Select installed Dashboard V0.9.0 folder",initialdir=str(default if default.exists() else default.parent))
    if not folder:return 0
    if not messagebox.askyesno("Dashboard patch","Update V0.9.0 build #213 to #220?\nClose all Dashboard windows. Project data will not be modified."):return 0
    from relocate import DEFAULT_DESTINATION
    choice=messagebox.askyesnocancel("Installation location","Move the entire application to "+DEFAULT_DESTINATION+"?\n\nYes: update and relocate.\nNo: update in current location.\nCancel: exit.")
    if choice is None:return 0
    destination=Path(DEFAULT_DESTINATION) if choice else None
    if destination and not messagebox.askokcancel("Confirm relocation","Dashboard.exe, viewers, runtime, and all installation support files will move. Existing project data stays in place. The destination must not exist."):
        return 0
    try:result=update(Path(folder),archive,destination)
    except Exception as exc:messagebox.showerror("Update / relocation failed",str(exc));return 1
    message=result["status"]+". You may now open Dashboard."
    if result.get("destination"):message+="\nApplication folder: "+result["destination"]
    if result.get("warning"):message+="\n"+result["warning"]
    messagebox.showinfo("Dashboard V0.9.0",message)
    return 0

if __name__=="__main__":sys.exit(main())
