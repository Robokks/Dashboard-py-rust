"""Independent report/retention worker. Only finalized test records are exported."""
import csv
import hashlib
import io
import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic
from uuid import uuid4

from ..configuration.shifts import IST
from . import press_reports, report_exports, report_paths
from .log_recovery import write_manifest

ARCHIVE="Regular_Archive"
DEFAULT={"archive_enabled":False,"retention_days":365,"pdf_enabled":False,
         "pdf_root":"","csv_enabled":False,"csv_root":""}

def validate(value):
    if not isinstance(value,dict) or set(value)!=set(DEFAULT):
        raise ValueError("Invalid automatic output configuration")
    for key in ("archive_enabled","pdf_enabled","csv_enabled"):
        if type(value[key]) is not bool:raise ValueError("Invalid "+key)
    if type(value["retention_days"]) is not int or not 1<=value["retention_days"]<=3650:
        raise ValueError("Retention must be 1–3650 days")
    result=dict(value)
    for key in ("pdf_root","csv_root"):
        path=value[key]
        if not isinstance(path,str) or len(path)>1024 or any(ord(c)<32 for c in path):
            raise ValueError("Invalid report destination")
        path=path.strip()
        if path and not Path(path).is_absolute():raise ValueError("Use an absolute destination or leave blank for the project reports folder")
        result[key]=path
    return result

def read_config(folder):
    path=Path(folder)/"automatic-outputs.json"
    return validate(json.loads(path.read_text(encoding="utf8"))) if path.exists() else dict(DEFAULT)

def save_config(folder,value):
    value=validate(value)
    write_manifest(Path(folder)/"automatic-outputs.json",value)
    return value

def atomic_file(path,data,replace=False):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name("."+uuid4().hex+".tmp")
    try:
        with temp.open("xb") as stream:
            stream.write(data);stream.flush();os.fsync(stream.fileno())
        if replace:os.replace(temp,path)
        elif os.name=="nt":temp.rename(path) # Windows rename refuses overwrite.
        else:os.link(temp,path) # atomic publication, refuses overwrite.
    finally:temp.unlink(missing_ok=True)

def safe_serial(value):
    raw=str(value or "")
    name=report_paths.safe_component(raw)
    reserved={"CON","PRN","AUX","NUL",*("COM"+str(i) for i in range(1,10)),*("LPT"+str(i) for i in range(1,10))}
    if name.upper() in reserved or name!=raw:
        name="Serial_"+name+"_"+hashlib.sha256(raw.encode()).hexdigest()[:10]
    return name

def day_folder(root,kind,day):
    return Path(root)/kind/day.strftime("%Y/%m/%d")

def daily_csv(rows):
    out=io.StringIO(newline="")
    writer=csv.writer(out)
    writer.writerow(["Test ID",*report_exports.HEADERS])
    for row in sorted(rows,key=lambda r:(r.get("started") or "",r["id"])):
        writer.writerow([report_exports.safe(row["id"]),*(report_exports.safe(report_exports.value_for(k,row.get(k))) for k in report_exports.KEYS)])
    return out.getvalue().encode("utf-8-sig")

def machine_idle_for_archive(telegram, *, healthy, fault_feedback, busy, logger_idle):
    """Require positive, fresh IDLE feedback; missing values are not idle."""
    status=telegram.get("bench_status")
    command=telegram.get("pc_command")
    faults=telegram.get("faults")
    return bool(healthy and fault_feedback and not busy and logger_idle
        and telegram.get("connected") is True and telegram.get("sequence_on") is False
        and type(status) is int and status==0
        and type(command) is int and command==0
        and isinstance(faults,list) and all(type(fid) is int and fid in (-1,0) for fid in faults))

def archive_regular(root,days,today=None,stop=lambda:False):
    """Move finalized recording directories on the same volume; never delete data.
    The viewer's existing four-level manifest format remains valid."""
    root=Path(root)
    cutoff=(today or datetime.now(IST).date())-timedelta(days=days)
    moved=0;errors=[]
    for group in root.iterdir():
        if stop():break
        if not group.is_dir() or group.is_symlink() or group.name==ARCHIVE:continue
        for path in group.glob("*/*/*/manifest.json"):
            if stop():return moved,errors
            folder=path.parent
            try:
                if not re.fullmatch(r"[0-9a-f]{32}",folder.name):continue
                day=date.fromisoformat(folder.parent.name)
                if folder.parent.parent.name!=str(day.year) or day>cutoff:continue
                if any(p.is_symlink() for p in (path,folder,folder.parent,folder.parent.parent)):continue
                manifest=json.loads(path.read_text(encoding="utf8"))
                if manifest.get("kind")!="regular" or manifest.get("id")!=folder.name or not manifest.get("files"):continue
                if any(not isinstance(n,str) or Path(n).name!=n or not (folder/n).is_file() or (folder/n).is_symlink() for n in manifest["files"]):
                    continue
                target=root/ARCHIVE/str(day.year)/day.isoformat()/folder.name
                target.parent.mkdir(parents=True,exist_ok=True)
                if target.exists():raise FileExistsError("Archive already contains recording "+folder.name)
                # Recheck immediately before each atomic same-volume move.
                # If the machine starts, leave remaining recordings untouched.
                if stop():return moved,errors
                folder.rename(target)
                moved+=1
            except (OSError,ValueError,TypeError) as exc:
                errors.append(f"{folder.name}: {type(exc).__name__}: {exc}")
    return moved,errors

class AutomaticOutputs:
    """Worker owns its read-only repository. Pending jobs survive restart."""
    def __init__(self,settings_folder,project,log_root,report_root,repository,ready,*,synthetic=False,interval=5,archive_ready=None):
        self.settings_folder=Path(settings_folder);self.project=Path(project)
        self.log_root=Path(log_root);self.report_root=Path(report_root)
        self.repository=repository;self.ready=ready;self.synthetic=synthetic
        self.archive_ready=archive_ready or ready
        self.jobs=self.settings_folder/"automatic-output-jobs";self.jobs.mkdir(exist_ok=True)
        self.stop=Event();self.wake=Event();self.lock=Lock()
        self.health={"state":"idle","error":None,"pending":0,"last_pdf":None,"last_csv":None,"archived":0}
        self.interval=interval;self.archive_due=0
        self.thread=Thread(target=self.run,name="Automatic reports and archive",daemon=True)
        self.thread.start()
    def metric(self,**values):
        with self.lock:self.health.update(values)
    def status(self):
        with self.lock:return dict(self.health)
    def enqueue(self,uid):
        # Called on DB executor after master close commits. No PDF/CSV work here.
        config=read_config(self.settings_folder)
        if not (config["pdf_enabled"] or config["csv_enabled"]):return
        if not re.fullmatch(r"[0-9a-f]{32}",uid):raise ValueError("Invalid test ID")
        path=self.jobs/(uid+".json")
        if not path.exists():
            write_manifest(path,{"uid":uid,"config":config,"pdf_done":not config["pdf_enabled"],"csv_done":not config["csv_enabled"],"pdf_path":None,"pdf_sha":None})
        self.wake.set()
    def render_job(self,path,repo,active):
        job=json.loads(path.read_text(encoding="utf8"))
        config=validate(job["config"])
        # Disable stops queued output; the job is retained for later re-enable.
        if (job["pdf_done"] or not active["pdf_enabled"]) and (job["csv_done"] or not active["csv_enabled"]):return
        detail=repo.detail(job["uid"])
        if not detail or not detail["general"].get("ended"):return
        if not detail.get("report"):
            # Aborted/no final PLC datalog: no individual or summary output trigger.
            path.unlink();return
        row=press_reports.inspection(detail)
        stamp=press_reports.timestamp(row["started"])
        if stamp is None:raise ValueError("Report has no valid test start")
        day=stamp.date()
        def root(key):
            dest=Path(config[key]) if config[key] else self.report_root
            return dest/"Demo" if self.synthetic else dest
        prefix="DEMO_" if self.synthetic else ""
        if not job["pdf_done"] and active["pdf_enabled"]:
            folder=day_folder(root("pdf_root"),"Report",day)
            serial=prefix+safe_serial(row["serial"])
            repeat=row.get("repeat_no") or 0
            if repeat:serial+=f"_Repeat_{repeat}"
            if not job["pdf_path"]:
                output=folder/(serial+".pdf")
                if output.exists():output=folder/(serial+"_"+job["uid"]+".pdf")
                job["pdf_path"]=str(output)
            output=Path(job["pdf_path"])
            published=output.is_file() and job["pdf_sha"] and hashlib.sha256(output.read_bytes()).hexdigest()==job["pdf_sha"]
            if not published:
                if output.exists():
                    output=folder/(serial+"_"+job["uid"]+"_"+uuid4().hex[:8]+".pdf")
                    job["pdf_path"]=str(output)
                data=report_exports.export_pdf([row],"reports",{"demo_data":self.synthetic})
                job["pdf_sha"]=hashlib.sha256(data).hexdigest()
                write_manifest(path,job)
                atomic_file(output,data)
            job["pdf_done"]=True;write_manifest(path,job);self.metric(last_pdf=str(output))
        if not job["csv_done"] and active["csv_enabled"]:
            # Regenerate the full day atomically, including every completed
            # datalog for that day (one row per test, never duplicated on retry).
            selected={"from_date":day.isoformat(),"to_date":day.isoformat()}
            rows=[r for r in press_reports.query(repo,selected) if r.get("ended") and r.get("datalog_received")]
            output=day_folder(root("csv_root"),"Summary",day)/(prefix+"Summary_"+day.isoformat()+".csv")
            atomic_file(output,daily_csv(rows),replace=True)
            job["csv_done"]=True;write_manifest(path,job);self.metric(last_csv=str(output))
        if job["pdf_done"] and job["csv_done"]:path.unlink()
    def cycle(self):
        config=read_config(self.settings_folder)
        jobs=sorted(self.jobs.glob("*.json"))
        self.metric(pending=len(jobs))
        if not self.ready() or self.stop.is_set():return
        if jobs and (config["pdf_enabled"] or config["csv_enabled"]):
            repo=self.repository()
            errors=[]
            try:
                attempted=0
                for path in jobs:
                    if attempted>=50 or self.stop.is_set() or not self.ready():break
                    try:
                        pending=json.loads(path.read_text(encoding="utf8"))
                        if (pending["pdf_done"] or not config["pdf_enabled"]) and (pending["csv_done"] or not config["csv_enabled"]):continue
                        attempted+=1
                        self.metric(state="reporting")
                        self.render_job(path,repo,config)
                    except Exception as exc:errors.append(type(exc).__name__+": "+str(exc))
            finally:repo.close()
            self.metric(error=errors[-1] if errors else None,pending=sum(1 for _ in self.jobs.glob("*.json")))
        if config["archive_enabled"] and monotonic()>=self.archive_due and self.ready() and self.archive_ready() and not self.stop.is_set():
            self.metric(state="archiving")
            paused=False
            def should_pause():
                nonlocal paused
                paused=self.stop.is_set() or not self.ready() or not self.archive_ready()
                return paused
            moved,errors=archive_regular(self.log_root,config["retention_days"],stop=should_pause)
            # A scan interrupted by production resumes at the next idle cycle,
            # rather than waiting for another full hour.
            self.archive_due=0 if paused else monotonic()+3600
            with self.lock:self.health["archived"]+=moved
            if errors:self.metric(error=errors[-1])
        self.metric(state="idle")
    def run(self):
        while not self.stop.is_set():
            try:self.cycle()
            except Exception as exc:self.metric(state="error",error=type(exc).__name__+": "+str(exc))
            self.wake.wait(self.interval);self.wake.clear()
    def refresh(self):
        self.archive_due=0;self.wake.set()
    def close(self):
        self.stop.set();self.wake.set();self.thread.join(timeout=30)
        if self.thread.is_alive():raise RuntimeError("Automatic report worker did not stop")
