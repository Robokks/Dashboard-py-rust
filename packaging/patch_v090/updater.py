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

APP_MUTEXES=(
    ("DynaspedeDashboardSimulator","Dashboard"),
    ("Dynaspede_report_viewer","Report Viewer"),
    ("Dynaspede_data_viewer","Data Viewer"),
    ("Dynaspede_user_manager","User Manager"),
    ("Dynaspede_backup_restore","Backup & Restore Manager"),
)

@contextmanager
def reserve_mutexes(names):
    if os.name!="nt":
        yield;return
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    kernel.CreateMutexW.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_wchar_p]
    kernel.CreateMutexW.restype=ctypes.c_void_p
    kernel.CloseHandle.argtypes=[ctypes.c_void_p]
    kernel.CloseHandle.restype=ctypes.c_int
    handles=[]
    try:
        for name,label in names:
            ctypes.set_last_error(0)
            h=kernel.CreateMutexW(None,0,"Local\\"+name)
            error=ctypes.get_last_error()
            if not h:raise OSError(f"Cannot check {label}: Windows error {error}")
            handles.append(h)
            if error==183:
                raise RuntimeError(f"{label} is already running (or reserved by another updater). Close it normally before retrying.")
        yield
    finally:
        for h in reversed(handles):kernel.CloseHandle(h)

def closed_apps():
    return reserve_mutexes(APP_MUTEXES)

def updater_instance():
    return reserve_mutexes((("DynaspedeDashboardPatchUpdater","Dashboard Patch Updater"),))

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
    with closed_apps():
        return _apply_locked(root,archive,fault_after=fault_after)

def _apply_locked(root,archive,*,fault_after=None):
    root=root.absolute()
    work=root/".dashboard-patch-213-220"
    if link(work):raise ValueError("Invalid patch recovery folder")
    with ZipFile(archive) as z:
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
    with closed_apps():
        physical=root.resolve() if link(root) else root
        result=_apply_locked(physical,archive)
        if destination is not None:
            result.update(relocate(root,destination))
        return result

def main():
    # Reserve one updater for the whole UI lifetime, including prompts.
    # PyInstaller onefile parent/child are normal; only the child executes main.
    try:
        with updater_instance():return run()
    except RuntimeError as exc:
        if "--apply" in sys.argv:
            if "--result" in sys.argv:
                index=sys.argv.index("--result")+1
                if index<len(sys.argv):Path(sys.argv[index]).write_text(json.dumps({"ok":False,"error":str(exc)}),encoding="utf8")
        else:
            import tkinter as tk
            from tkinter import messagebox
            root=tk.Tk();root.withdraw()
            messagebox.showerror("Dashboard patch",str(exc),parent=root)
            root.destroy()
        return 1

def run():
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
    # Keep the window responsive during hashing, backup and cross-volume copy.
    import threading
    import queue
    from tkinter import ttk
    result_queue=queue.Queue()
    progress=tk.Toplevel(root)
    progress.title("Dashboard patch update")
    progress.resizable(False,False)
    progress.protocol("WM_DELETE_WINDOW",lambda:None)
    ttk.Label(progress,text="Updating Dashboard application files",font=("Segoe UI",12,"bold")).pack(padx=28,pady=(20,8))
    ttk.Label(progress,text="Verifying checksums, applying the patch and relocating if selected.\nDo not launch Dashboard or close this updater.",justify="center").pack(padx=28,pady=8)
    bar=ttk.Progressbar(progress,mode="indeterminate",length=390)
    bar.pack(padx=28,pady=(8,20));bar.start(15)
    def worker():
        try:result_queue.put((update(Path(folder),archive,destination),None))
        except Exception as exc:result_queue.put((None,str(exc)))
    def poll():
        if result_queue.empty():
            root.after(100,poll);return
        progress.destroy();root.quit()
    threading.Thread(target=worker,daemon=False).start()
    root.after(100,poll);root.mainloop()
    result,error=result_queue.get()
    if error:messagebox.showerror("Update / relocation failed",error,parent=root);return 1
    message=result["status"]+". You may now open Dashboard."
    if result.get("destination"):message+="\nApplication folder: "+result["destination"]
    if result.get("warning"):message+="\n"+result["warning"]
    messagebox.showinfo("Dashboard V0.9.0",message)
    return 0

if __name__=="__main__":sys.exit(main())
