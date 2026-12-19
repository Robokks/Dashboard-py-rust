"""Offline, portable deployment archives. No live writes or database overwrite."""
import csv
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from .configuration.data_layout import DataLayout, MARKER
from .configuration.settings import DEFAULTS, validate as validate_settings
from .configuration.download_sources import load_sources
from .storage.connection import load as load_database
from .security.project_lock import ProjectLock
from .plc.plc_engineering import load_connection, save_connection

MODES = ("configuration", "database", "complete")
ROOTS = {"project", "external", "extra", "server-database"}
MANIFEST = "manifest.json"
MAX_ENTRIES = 100000
CHUNK = 1024 * 1024
RESERVED = {"CON", "PRN", "AUX", "NUL", *("COM"+str(i) for i in range(1,10)), *("LPT"+str(i) for i in range(1,10))}


def safe_name(name):
    if not isinstance(name, str) or len(name)>2048 or "\\" in name:
        raise ValueError("Unsafe archive path")
    p = PurePosixPath(name)
    if p.is_absolute() or len(p.parts)<2 or p.parts[0] not in ROOTS or name != p.as_posix():
        raise ValueError("Unsafe archive path: "+name)
    for part in p.parts:
        if part in (".","..") or part.endswith((".", " ")) or any(ord(c)<32 or c in '<>:"|?*' for c in part) or part.split(".")[0].upper() in RESERVED:
            raise ValueError("Unsafe Windows file name: "+part)
    return p


def project_layout(project):
    project=Path(project)
    if not project.is_dir() or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}",project.name):
        raise ValueError("Select the existing project folder (for example seal-press-demo)")
    marker=project/MARKER
    if marker.exists() and marker.read_text(encoding="utf8").strip()!="1":
        raise ValueError("Unsupported project data layout")
    return DataLayout(project,marker.exists())


def regular_file(path):
    if path.is_symlink() or not path.is_file() or getattr(path.stat(), "st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",1024):
        raise ValueError("Missing, linked or unsupported file: "+str(path))
    return path


def walk_files(root, skip_top=(), progress=lambda message:None):
    def fail(error):raise error
    for directory, dirs, files in os.walk(root,followlinks=False,onerror=fail):
        base=Path(directory)
        if base==root:dirs[:]=[name for name in dirs if name not in skip_top]
        dirs[:]=[name for name in dirs if name!="__pycache__" and not name.startswith(".deployment-")]
        progress("Scanning: "+str(base))
        for name in dirs:
            p=base/name
            if p.is_symlink() or getattr(p.stat(),"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",1024):
                raise ValueError("Linked directory is not portable: "+str(p))
        dirs.sort()
        for name in sorted(files):
            yield base/name


def omitted(path):
    name=path.name.lower()
    return (name in ("initial-admin-password.txt","demo-license-public.pem") or name.endswith((".dpapi",".lock",".tmp","-wal","-shm","-journal"))
            or ".pending" in path.parts or "__pycache__" in path.parts)


def popup_paths(settings):
    for popup in settings.get("popups",[]):
        for item in popup.get("content",[]):
            if item.get("type") in ("image","video") and item.get("path"):
                yield item["path"]
        # Normalized popup.media is an API URL, not the engineering file.
        # The content.path above is the authoritative source.


def sqlite_snapshot(source, target, progress=lambda message:None):
    from time import monotonic
    busy_since=None
    def update(status,remaining,total):
        nonlocal busy_since
        if status in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED):
            if busy_since is None:busy_since=monotonic()
            if monotonic()-busy_since>10:raise RuntimeError("SQLite is busy; close all applications")
        else:busy_since=None
        progress(f"Database snapshot: {source.name} · {total-remaining}/{total} pages")
    with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as src, closing(sqlite3.connect(target,timeout=5)) as dst:
        src.backup(dst,pages=256,progress=update,sleep=.05)
        db_progress=lambda:(progress("Checking SQLite integrity: "+source.name),0)[1]
        dst.set_progress_handler(db_progress,100000)
        if dst.execute("PRAGMA integrity_check").fetchone()[0]!="ok":
            raise ValueError("SQLite integrity failure: "+source.name)


def verify_sqlite_catalog(folder, progress=lambda message:None):
    master=folder/"sim.sqlite"
    with closing(sqlite3.connect(master.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"master","report","fault"}<=tables:
            raise ValueError("Master database schema is incomplete")
        if "fault_lifecycle" in tables and db.execute("SELECT 1 FROM fault_lifecycle l LEFT JOIN fault f ON f.id=l.event_id WHERE f.id IS NULL LIMIT 1").fetchone():
            raise ValueError("Fault lifecycle has a missing event")
        if "gp_reference" not in tables:return
        if db.execute("SELECT 1 FROM gp_reference r LEFT JOIN master m ON m.id=r.test_id WHERE m.id IS NULL LIMIT 1").fetchone():
            raise ValueError("Missing master test for performance record")
        for (name,) in db.execute("SELECT DISTINCT database_name FROM gp_reference"):
            if not re.fullmatch(r"general_performance_[1-9][0-9]{0,5}_[0-9]{4}",name):
                raise ValueError("Invalid performance database reference")
            shard=folder/(name+".sqlite")
            regular_file(shard)
            progress("Checking performance references: "+name)
            with closing(sqlite3.connect(shard.resolve().as_uri()+"?mode=ro",uri=True)) as rows:
                for index,(request,test,captured) in enumerate(db.execute("SELECT request,test_id,captured FROM gp_reference WHERE database_name=?",(name,)),1):
                    if index%256==0:progress(f"Checking {name}: {index} records")
                    if rows.execute("SELECT test_id,captured FROM report WHERE request=?",(request,)).fetchone()!=(test,captured):
                        raise ValueError("Missing or mismatched performance record: "+name)

def create_backup(project, destination, mode, app_root, *, extra_folder=None, server_backup=None, progress=lambda message:None):
    project=Path(project).resolve();destination=Path(destination).resolve();app_root=Path(app_root)
    if mode not in MODES:raise ValueError("Unknown backup mode")
    layout=project_layout(project)
    if destination.is_relative_to(project) or destination.exists() or destination.suffix.lower()!=".zip":
        raise ValueError("Choose a new ZIP file outside the project directory")
    if not destination.parent.is_dir():raise ValueError("Backup destination folder does not exist")
    lock=ProjectLock(project)
    try:lock.acquire()
    except RuntimeError as exc:
        raise RuntimeError("Project is in use. Finish the test safely, exit Dashboard and close all viewers, then retry backup. Do not delete the project lock.") from exc
    pending=destination.with_name("."+destination.name+"."+uuid4().hex+".pending")
    try:
        cfg=layout.folder("settings")
        if load_database(cfg,pending=True):raise ValueError("Restart Dashboard to finish the pending database configuration before backup")
        db=load_database(cfg)
        settings_path=cfg/"settings.json"
        settings=validate_settings(json.loads(settings_path.read_text(encoding="utf8")) if settings_path.exists() else DEFAULTS)
        if mode!="configuration" and db["backend"]!="sqlite" and not server_backup:
            raise ValueError("Remote database selected: supply a folder containing DBA-verified native master and performance backups")
        if server_backup and (mode=="configuration" or db["backend"]=="sqlite"):raise ValueError("Native database files require a remote database and database/complete mode")
        if extra_folder and mode=="database":raise ValueError("Extra engineering files require configuration or complete mode")
        entries={};refs={};sources={};entry_names=set();generated={}
        def add(name,path):
            name=safe_name(name).as_posix()
            if name.casefold() in entry_names:raise ValueError("Duplicate archive entry: "+name)
            entry_names.add(name.casefold())
            entries[name]=regular_file(Path(path))
        # Preserve the source layout and all engineering files; exclude prior backup
        # archives, process locks, SQLite sidecars (captured by SQLite backup API).
        log_names={settings[k]["folder"] for k in ("regular","critical")}
        skip={"backups","engineering_exports"}
        if mode=="configuration":skip.update({"logs","reports","audit","database"} if layout.organized else log_names|{"reports","Regular_Archive","automatic-output-jobs"})
        if mode=="database":skip.update({"logs","reports","audit","configuration","security","inputs","media","diagnostics","commissioning","native_database_backup"}|log_names)
        scan_root=layout.folder("database") if mode=="database" else project
        for path in walk_files(scan_root,skip_top=skip,progress=progress):
            rel=path.relative_to(project)
            if rel.parts[0] in ("backups","engineering_exports") or omitted(rel) or rel.name=="profile-definition.json":continue
            is_db=(path.parent==layout.folder("database") and (path.name=="sim.sqlite" or (path.name.startswith("general_performance_") and path.suffix==".sqlite")))
            is_history=(rel.parts[0] in ({"logs","reports","audit","database"} if layout.organized else log_names|{"reports","audit.jsonl","Regular_Archive","automatic-output-jobs"}) or is_db)
            if mode=="database" and (not is_db or db["backend"]!="sqlite"):continue
            if mode=="configuration" and (is_history or "automatic-output-jobs" in rel.parts):continue
            add("project/"+rel.as_posix(),path)
        if mode!="database":
            local_profile=cfg/"profile-definition.json"
            custom=os.getenv("DASHBOARD_PROFILE_DIR")
            profile_path=(Path(custom)/(project.name+".json") if custom else local_profile if local_profile.is_file() else app_root/"config"/"profiles"/(project.name+".json"))
            profile_data=json.loads(regular_file(profile_path).read_text(encoding="utf8"))
            if profile_data.get("id")!=project.name or profile_data.get("schema_version")!=1:raise ValueError("Invalid source profile definition")
            add("project/"+(cfg.relative_to(project)/"profile-definition.json").as_posix(),profile_path)
            def collect(raw,kind):
                if not raw:return
                if kind=="popup" and raw.startswith("/assets/"):
                    regular_file(app_root/"frontend"/raw.removeprefix("/assets/"))
                    return
                source=Path(raw.replace("\\","/") if kind=="popup" else raw)
                if not source.is_absolute():
                    if kind!="popup":raise ValueError("Download source must be an absolute path")
                    source=project/source
                    if not source.resolve().is_relative_to(project):raise ValueError("Popup media escapes the project")
                source=regular_file(source)
                canonical=str(source.resolve())
                if canonical not in sources:
                    name="external/"+hashlib.sha256(canonical.encode()).hexdigest()[:24]+"/"+source.name
                    add(name,source);sources[canonical]=name
                refs[raw]=sources[canonical]
            for groups in load_sources(layout.folder("downloads")/"download-sources.json",settings["recipes"]).values():
                for raw in groups.values():collect(raw,"download")
            for raw in popup_paths(settings):collect(raw,"popup")
            # Human-readable engineering exports accompany the authoritative JSON.
            from .configuration.sequence_ids import read as read_ids, export_xlsx
            from .plc.plc_engineering import export_plc_map
            from .plc.tag_editor import MappingDraft
            from .plc.tag_workbook import export_tags
            from .plc.sim_plc import demo_map
            catalog=read_ids(cfg/"sequence-ids.json",{"steps":profile_data.get("steps",{}),"interlocks":profile_data.get("interlocks",{})})
            prefix="project/engineering_exports/"
            generated[prefix+"Sequence_Interlock_IDs.xlsx"]=export_xlsx(catalog)
            generated[prefix+"Simulator_Tags.xlsx"]=export_tags(settings["tags"])
            plc=layout.folder("plc")
            for filename,output,partial in (("real-active-map.json","Real_PLC_Map.xlsx",True),
                    ("sim-active-map.json","Simulator_PLC_Map.xlsx",False),
                    ("slmp-map-draft.json","PLC_Map_Draft.xlsx",False)):
                path=plc/filename
                if path.exists():generated[prefix+output]=export_plc_map(MappingDraft(path,profile_data,partial=partial).load(),partial=partial)
                elif filename=="sim-active-map.json":generated[prefix+output]=export_plc_map(demo_map(profile_data))
            if settings["popups"]:
                from .operator.popup_workbook import export_popups
                try:
                    csv_data=export_popups(settings["popups"])
                    generated[prefix+"Popup_Master.csv"]=csv_data if isinstance(csv_data,bytes) else csv_data.encode("utf-8-sig")
                except ValueError:
                    # Some valid descriptions cannot be represented safely in CSV.
                    # Preserve the complete source JSON instead.
                    generated[prefix+"Popup_Master.json"]=json.dumps(settings["popups"],ensure_ascii=False,indent=2).encode("utf-8")
            generated[prefix+"Recipes.json"]=json.dumps(settings["recipes"],ensure_ascii=False,indent=2).encode("utf-8")
        for folder,prefix in ((extra_folder,"extra"),(server_backup,"server-database")):
            if not folder:continue
            folder=Path(folder).resolve()
            if not folder.is_dir() or folder.is_relative_to(project) or project.is_relative_to(folder) or destination.is_relative_to(folder):
                raise ValueError("Select a separate input folder outside the project and backup destination")
            files=[p for p in walk_files(folder,progress=progress) if not omitted(p.relative_to(folder))]
            if not files:raise ValueError("Selected input folder is empty")
            for path in files:add(prefix+"/"+path.relative_to(folder).as_posix(),path)
        if mode!="configuration" and db["backend"]=="sqlite":
            master="project/"+(layout.folder("database").relative_to(project)/"sim.sqlite").as_posix()
            if master not in entries:raise ValueError("Master SQLite database not found")
            verify_sqlite_catalog(layout.folder("database"),progress)
        if not entries or len(entries)+len(generated)>MAX_ENTRIES:raise ValueError("Invalid number of backup files")
        records={}
        with tempfile.TemporaryDirectory(dir=destination.parent,prefix=".deployment-db-") as td, ZipFile(pending,"x",compression=ZIP_DEFLATED,compresslevel=3,allowZip64=True) as archive:
            for index,(name,source) in enumerate(sorted(entries.items()),1):
                progress(f"Backing up {index}/{len(entries)}: {name}")
                path=source
                before=source.stat()
                if name.startswith("project/") and source.suffix.lower()==".sqlite":
                    path=Path(td)/"snapshot.sqlite"
                    sqlite_snapshot(source,path,progress)
                h=hashlib.sha256();size=0
                with path.open("rb") as stream, archive.open(name,"w",force_zip64=True) as out:
                    for block in iter(lambda:stream.read(CHUNK),b""):
                        h.update(block);out.write(block);size+=len(block)
                        progress(f"Backing up {index}/{len(entries)}: {name} · {size/1048576:,.1f} MB")
                after=source.stat()
                if path!=source:path.unlink()
                if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):
                    raise ValueError("Source changed during backup; close all applications: "+source.name)
                records[name]={"size":size,"sha256":h.hexdigest()}
            for name,data in generated.items():
                if name.casefold() in entry_names:raise ValueError("Conflicting engineering export")
                archive.writestr(name,data)
                records[name]={"size":len(data),"sha256":hashlib.sha256(data).hexdigest()}
            manifest={"version":1,"created_utc":datetime.now(timezone.utc).isoformat(),"profile":project.name,
                      "mode":mode,"organized":layout.organized,"backend":db["backend"],"rollover_mb":db["rollover_mb"],
                      "files":records,"references":refs,
                      "server_backup_attached":bool(server_backup)}
            archive.writestr(MANIFEST,json.dumps(manifest,ensure_ascii=False,indent=2))
        progress("Verifying archive checksums…")
        verify_backup(pending,progress=progress)
        if destination.exists():raise FileExistsError("Backup already exists")
        progress("Publishing verified archive")
        pending.rename(destination)
        return manifest
    finally:
        pending.unlink(missing_ok=True)
        lock.close()


def read_manifest(archive):
    infos=archive.infolist()
    if len(infos)>MAX_ENTRIES+1 or len({i.filename.casefold() for i in infos})!=len(infos):
        raise ValueError("Duplicate or too many archive entries")
    info=archive.getinfo(MANIFEST)
    if info.file_size>32*1024*1024:raise ValueError("Manifest too large")
    manifest=json.loads(archive.read(info))
    if manifest.get("version")!=1 or manifest.get("mode") not in MODES or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}",str(manifest.get("profile",""))):
        raise ValueError("Unsupported deployment archive")
    if manifest.get("backend") not in ("sqlite","mysql","mssql") or type(manifest.get("organized")) is not bool or type(manifest.get("rollover_mb")) is not int or not 1<=manifest["rollover_mb"]<=102400:
        raise ValueError("Invalid database/layout metadata")
    files=manifest.get("files")
    if not isinstance(files,dict) or not files or set(files)!={i.filename for i in infos if i.filename!=MANIFEST}:raise ValueError("Manifest file list mismatch")
    for i in infos:
        if i.filename==MANIFEST:continue
        member=safe_name(i.filename)
        if omitted(Path(*member.parts[1:])) or (member.parts[0]=="project" and member.parts[1]=="backups"):
            raise ValueError("Excluded archive entry: "+i.filename)
        item=files[i.filename]
        if i.is_dir() or stat.S_ISLNK(i.external_attr>>16) or not isinstance(item,dict) or item.get("size")!=i.file_size or not re.fullmatch(r"[0-9a-f]{64}",str(item.get("sha256",""))):
            raise ValueError("Invalid archive entry: "+i.filename)
    refs=manifest.get("references")
    if not isinstance(refs,dict) or any(not isinstance(v,str) or not v.startswith("external/") or v not in files for v in refs.values()):
        raise ValueError("Invalid external file references")
    if manifest["backend"]=="sqlite" and manifest["mode"]!="configuration":
        master="project/database/sim.sqlite" if manifest["organized"] else "project/sim.sqlite"
        if master not in files:raise ValueError("Missing master database")
    if manifest["backend"]!="sqlite" and manifest["mode"]!="configuration" and not any(n.startswith("server-database/") for n in files):
        raise ValueError("Missing native database backup files")
    return manifest


def verify_backup(path, progress=lambda message:None):
    with ZipFile(path) as archive:
        m=read_manifest(archive)
        for index,(name,item) in enumerate(m["files"].items(),1):
            progress(f"Verifying {index}/{len(m['files'])}: {name}")
            h=hashlib.sha256();size=0
            with archive.open(name) as src:
                for block in iter(lambda:src.read(CHUNK),b""):
                    h.update(block);size+=len(block)
                    progress(f"Verifying {index}/{len(m['files'])}: {name} · {size/1048576:,.1f} MB")
            if size!=item["size"] or h.hexdigest()!=item["sha256"]:
                raise ValueError("Checksum mismatch: "+name)
        return m


def restore_backup(path, data_root, progress=lambda message:None):
    """Fresh destination only. Remap external paths; disable real PLC connection."""
    path=Path(path).resolve();data_root=Path(data_root).resolve()
    if not data_root.is_dir():raise ValueError("Choose an existing destination data root")
    m=verify_backup(path,progress)
    name=m["profile"]+("-database-restore" if m["mode"]=="database" else "")
    target=data_root/name
    if target.exists():raise FileExistsError("Destination exists; select an empty data root. No overwrite is permitted.")
    if shutil.disk_usage(data_root).free < sum(i["size"] for i in m["files"].values()):
        raise OSError("Insufficient disk space for restoration")
    stage=Path(tempfile.mkdtemp(prefix=".deployment-restore-",dir=data_root))
    try:
        def destination(member):
            p=safe_name(member);prefix=p.parts[0];rel=Path(*p.parts[1:])
            if prefix=="project":return rel
            return {"external":Path("inputs/deployment_sources"),"extra":Path("inputs/deployment_extra"),
                    "server-database":Path("native_database_backup")}[prefix]/rel
        seen=set()
        with ZipFile(path) as archive:
            if read_manifest(archive)!=m:raise ValueError("Archive changed during restore")
            for index,(member,item) in enumerate(m["files"].items(),1):
                rel=destination(member)
                key=rel.as_posix().casefold()
                if key in seen:raise ValueError("Conflicting restore path: "+key)
                seen.add(key)
                out=stage/rel;out.parent.mkdir(parents=True,exist_ok=True)
                progress(f"Restoring {index}/{len(m['files'])}: {member}")
                h=hashlib.sha256();size=0
                with archive.open(member) as source,out.open("xb") as dst:
                    for block in iter(lambda:source.read(CHUNK),b""):
                        dst.write(block);h.update(block);size+=len(block)
                        progress(f"Restoring {index}/{len(m['files'])}: {member} · {size/1048576:,.1f} MB")
                if size!=item["size"] or h.hexdigest()!=item["sha256"]:raise ValueError("Restore checksum mismatch: "+member)
                if member.startswith("project/") and out.suffix.lower()==".sqlite":
                    with closing(sqlite3.connect(out.resolve().as_uri()+"?mode=ro",uri=True)) as db:
                        if db.execute("PRAGMA integrity_check").fetchone()[0]!="ok":raise ValueError("Restored SQLite integrity failure: "+member)
        if m["backend"]=="sqlite" and m["mode"]!="configuration":
            verify_sqlite_catalog(stage/"database" if m["organized"] else stage,progress)
        if m["organized"]:(stage/MARKER).write_text("1\n",encoding="utf8")
        if m["mode"]!="database":
            layout=DataLayout(stage,m["organized"])
            for folder in ("settings","plc","downloads","database"):
                layout.folder(folder).mkdir(parents=True,exist_ok=True)
            remap={raw:str(target/destination(member)) for raw,member in m["references"].items()}
            cfg=layout.folder("settings")
            auto=cfg/"automatic-outputs.json"
            if auto.exists():
                from .recording.automatic_outputs import read_config, save_config
                saved=read_config(cfg)
                (stage/"commissioning").mkdir(exist_ok=True)
                (stage/"commissioning"/"automatic-outputs.original.json").write_text(json.dumps(saved,indent=2),encoding="utf8")
                save_config(cfg,{**saved,"pdf_root":"","csv_root":"","archive_enabled":False,"pdf_enabled":False,"csv_enabled":False})
                # Pending jobs retain identity but not the old PC's destination.
                for jobpath in (cfg/"automatic-output-jobs").glob("*.json"):
                    job=json.loads(jobpath.read_text(encoding="utf8"))
                    job["config"].update(pdf_root="",csv_root="")
                    job.update(pdf_path=None,pdf_sha=None)
                    jobpath.write_text(json.dumps(job,indent=2),encoding="utf8")
            settings_path=cfg/"settings.json"
            if settings_path.exists():
                settings=json.loads(settings_path.read_text(encoding="utf8"))
                for popup in settings.get("popups",[]):
                    for item in popup.get("content",[]):
                        if item.get("type") in ("image","video") and item.get("path") in remap:item["path"]=remap[item["path"]]
                    if popup.get("media") in remap:popup["media"]=remap[popup["media"]]
                settings_path.write_text(json.dumps(validate_settings(settings),ensure_ascii=False,indent=2),encoding="utf8")
            sources=layout.folder("downloads")/"download-sources.csv"
            if sources.exists():
                with sources.open(encoding="utf-8-sig",newline="") as stream:rows=list(csv.DictReader(stream))
                with sources.open("w",encoding="utf-8-sig",newline="") as stream:
                    writer=csv.DictWriter(stream,fieldnames=["profile","group","path"]);writer.writeheader()
                    for row in rows:row["path"]=remap.get(row["path"],row["path"]);writer.writerow(row)
            legacy=sources.with_suffix(".json")
            if legacy.exists():
                groups=json.loads(legacy.read_text(encoding="utf8"))
                for values in groups.values():
                    for key,raw in values.items():values[key]=remap.get(raw,raw)
                legacy.write_text(json.dumps(groups,ensure_ascii=False,indent=2),encoding="utf8")
            # Preserve database type explicitly, including source environment defaults.
            (cfg/"database.json").write_text(json.dumps({"backend":m["backend"],"rollover_mb":m["rollover_mb"]},indent=2),encoding="utf8")
            connection_path=layout.folder("plc")/"plc-connection.json"
            connection=load_connection(connection_path)
            # Preserve approved hardware settings for manual commissioning; never
            # connect to a real PLC merely because a backup was restored.
            commissioning=stage/"commissioning";commissioning.mkdir(exist_ok=True)
            original=commissioning/"plc-connection.original.json"
            if not original.exists() or connection["engine"]!="internal":
                original.write_text(json.dumps(connection,indent=2),encoding="utf8")
            save_connection(connection_path,{**connection,"engine":"internal"})
        if target.exists():raise FileExistsError("Destination appeared during restore")
        progress("Publishing verified restored project")
        stage.rename(target)
        return target,m
    finally:
        if stage.exists():shutil.rmtree(stage)
