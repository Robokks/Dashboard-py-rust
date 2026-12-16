"""Create a differential local Dashboard patch; never modify either input tree."""
import argparse
import hashlib
import json
import os
import re
import stat
import zipfile
from pathlib import Path, PurePosixPath

APPS = ("Dashboard", "ReportViewer", "DataViewer", "UserManager")
OPTIONAL_APPS = ("SoftwareUpdater",)
EXES = {"Dashboard.exe", *(f"{app}/{app}.exe" for app in (*APPS[1:], *OPTIONAL_APPS))}
PREFIXES = ("_internal/", *(f"{app}/_internal/" for app in (*APPS[1:], *OPTIONAL_APPS)))
EXTRA = {"icons/backup.ico"}
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

def valid_path(name):
    if not isinstance(name,str) or not name or "\\" in name or name.startswith("/"):
        return False
    parts=name.split("/")
    for p in parts:
        if (not p or p in (".","..") or p.endswith((" ",".")) or
            re.search(r'[<>:"|?*\x00-\x1f]',p) or
            re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?",p)):
            return False
    return name in EXES or name in EXTRA or any(name.startswith(p) for p in PREFIXES)

def check_regular(path):
    st=path.lstat()
    if path.is_symlink() or getattr(st,"st_file_attributes",0)&REPARSE:
        raise ValueError(f"Link/reparse point is not supported: {path}")
    return st

def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def inventory(root):
    root=Path(root).absolute()
    if not root.is_dir():raise ValueError(f"Package folder missing: {root}")
    for p in (root,*root.parents):check_regular(p)
    files={}
    def add(p):
        st=check_regular(p)
        if not stat.S_ISREG(st.st_mode):raise ValueError(f"Not a regular file: {p}")
        name=p.relative_to(root).as_posix()
        if not valid_path(name):raise ValueError(f"Invalid package path: {name}")
        files[name]=digest(p)
    for name in sorted(EXES):
        p=root/name
        if name.startswith('SoftwareUpdater/') and not p.parent.exists() and not p.parent.is_symlink():continue
        if not p.is_file():raise ValueError(f"Missing application executable: {p}")
        add(p)
    for prefix in PREFIXES:
        folder=root/prefix.rstrip("/")
        if prefix.startswith("SoftwareUpdater/") and not folder.parent.exists() and not folder.parent.is_symlink():continue
        if not folder.is_dir():raise ValueError(f"Missing runtime folder: {folder}")
        for p in (folder,*[f for f in folder.parents if f!=root and root in f.parents]):
            check_regular(p)
        for directory,dirs,names in os.walk(folder,followlinks=False):
            for name in dirs:check_regular(Path(directory)/name)
            for name in names:add(Path(directory)/name)
    for name in EXTRA:
        p=root/name
        if p.exists() or p.is_symlink():
            check_regular(p.parent);add(p)
    if len({p.casefold() for p in files})!=len(files):raise ValueError("Case-insensitive duplicate package paths")
    return files

def create(base,new,output):
    base,new,output=map(lambda p:Path(os.path.abspath(p)),(base,new,output))
    if base==new or base in new.parents or new in base.parents:
        raise ValueError("Use two separate complete package directories")
    if base in output.parents or new in output.parents:
        raise ValueError("Patch output must be outside both input package folders")
    old=inventory(base);target=inventory(new)
    if any(p.casefold().endswith("/config/demo-license-public.pem") for p in (*old,*target)):
        raise ValueError("Production patch cannot include demo edition files")
    # Reject case-only renames: Windows treats these paths as the same file.
    names={}
    for p in (*old,*target):
        if p.casefold() in names and names[p.casefold()]!=p:raise ValueError(f"Case-only rename: {p}")
        names[p.casefold()]=p
    changed=sorted(p for p,h in target.items() if old.get(p)!=h)
    removed=sorted(set(old)-set(target))
    if removed:raise ValueError("Patch would remove package files; no-deletion patch refused. Review clean builds: "+", ".join(removed[:12]))
    if not changed:raise ValueError("No package changes")
    manifest={"format":1,"product":"Dynaspede.Dashboard","base":[{"path":p,"sha256":h} for p,h in sorted(old.items())],
        "target":[{"path":p,"sha256":h} for p,h in sorted(target.items())],"changed":changed,"removed":removed}
    output.parent.mkdir(parents=True,exist_ok=True)
    if output.exists():raise FileExistsError(f"Output already exists: {output}")
    stream=output.open("xb")
    try:
        with stream, zipfile.ZipFile(stream,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            z.writestr("manifest.json",json.dumps(manifest,separators=(",",":")))
            for p in changed:
                source=new/PurePosixPath(p)
                check_regular(source)
                z.write(source,"payload/"+p)
        # Check bytes written before reporting success (source may have changed during packaging).
        with zipfile.ZipFile(output) as z:
            for p in changed:
                with z.open("payload/"+p) as f:
                    if hashlib.file_digest(f,"sha256").hexdigest()!=target[p]:
                        raise ValueError(f"Source file changed during packaging: {p}")
    except BaseException:
        output.unlink(missing_ok=True)
        raise
    return len(changed),len(removed),output.stat().st_size

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base");parser.add_argument("new");parser.add_argument("output")
    args=parser.parse_args()
    changed,removed,size=create(args.base,args.new,args.output)
    print(f"Patch: {changed} changed/new files, {removed} obsolete files, {size/1024**2:.2f} MiB")

if __name__=="__main__":main()
