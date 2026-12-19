"""Independent TDMS writer: one worker owns files, state and the critical ring."""
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from queue import Queue, Full
from threading import Thread, Lock
from time import monotonic
import math
import re
import uuid
import numpy as np
from nptdms import TdmsWriter, ChannelObject
from .logger_journal import RecordingJournal, UNITS
from .critical_log import CriticalRing, telemetry_columns, recover_critical_logs
from .log_recovery import recover_logs, write_manifest
from ..configuration.shifts import IST

CHANNELS=("speed","torque","pressure","temperature","power","step","bench_status","pc_command")
def safe_serial(serial):
    return re.sub(r"[^A-Za-z0-9_.-]","_",serial)[:80].strip(".") or "component"

def write_samples(path,rows,mode="w",channels=CHANNELS):
    """Write one complete TDMS segment; preserve acquisition time as epoch seconds."""
    if not rows:return
    with TdmsWriter(path,mode=mode) as w:
        w.write_segment([ChannelObject("Data",k,np.asarray([r[i] for r in rows],dtype=np.float64),properties={"unit_string":"s since epoch" if k=="timestamp" else UNITS.get(k,"")})
                         for i,k in enumerate(("timestamp",)+tuple(channels))])

class LoggingEngine:
    def __init__(self,root,settings):
        self.root=Path(root)
        self.settings=settings
        self.queue=Queue(maxsize=1024)
        self.lock=Lock()
        self.health={"state":"idle","dropped":0,"written":0,"error":None,"regular":None,"critical":None}
        self.reg=None;self.crit=None;self.previous=False
        self.health["recovery"]=recover_logs(self.root,CHANNELS,write_samples)+recover_critical_logs(self.root)
        self.thread=Thread(target=self.run,name="TDMS writer",daemon=True)
        self.thread.start()
    def metric(self,**kwargs):
        with self.lock:self.health.update(kwargs)
    def status(self):
        with self.lock:return dict(self.health)
    def submit(self,snapshot,test):
        try:self.queue.put_nowait((monotonic(),datetime.now(timezone.utc).timestamp(),dict(snapshot),dict(test) if test else None))
        except Full:
            with self.lock:self.health["dropped"]+=1
    def new(self,kind,t,test,wall=None):
        cfg=dict(self.settings.value[kind])
        if kind=="critical":
            folder=self.root/cfg["folder"];folder.mkdir(parents=True,exist_ok=True)
            year=datetime.fromtimestamp(wall,IST).strftime("%Y")
            path=folder/(year+".tdms")
            ring=CriticalRing(path,cfg["max_mb"])
            return {"path":path,"cfg":cfg,"last":-1e20,"checkpoint":t-30,"ring":ring,"due":None,"faults":None,"gap":False}
        folder=self.root/cfg["folder"]/datetime.now(IST).strftime("%Y/%Y-%m-%d")
        folder.mkdir(parents=True,exist_ok=True)
        ident=uuid.uuid4().hex
        label=safe_serial(test["serial"])+("_"+str(test["repeat_no"]) if test["repeat_no"] else "") if test else "Critical"
        # Unique directory prevents accidental overwrite; basename preserves serial/repeat.
        folder=folder/ident;folder.mkdir()
        write_manifest(folder/"recording-state.json",{"kind":kind,"test":test,"max_mb":cfg["max_mb"],"filename":label+".tdms"})
        return {"id":ident,"folder":folder,"name":label,"cfg":cfg,"last":-1e20,"due":None,"rows":deque(),"segment":1,"test":test,"checkpoint":t,"path":folder/(label+".tdms"),"journal":None,"journaled":False}
    def flush_regular(self,ctx):
        rows=ctx["rows"]
        if not rows:return
        if ctx.get("failed"):raise RuntimeError("TDMS write failed; recover from recording journal")
        p=ctx["path"]
        # Conservative estimate, segment boundaries rather than per-sample file splitting.
        if p.exists() and p.stat().st_size+len(rows)*max(1024,8*(len(ctx["channels"])+1))>ctx["cfg"]["max_mb"]*1024**2:
            ctx["segment"]+=1;p=ctx["folder"]/(ctx["name"]+"_Part%03d.tdms"%ctx["segment"]);ctx["path"]=p
        # Persist the batch before TDMS writing. Keep the journal for recovery.
        # A failed TDMS write leaves a durable record and an explicit error.
        if ctx["journal"] is None:
            ctx["journal"]=RecordingJournal(ctx["folder"]/"recording.sqlite",ctx["channels"],{"test":ctx["test"],"kind":"regular"})
        if not ctx["journaled"]:
            ctx["journal"].append(rows)
            ctx["journaled"]=True
        try:
            write_samples(p,rows,"a" if p.exists() else "w",ctx["channels"])
        except Exception:
            # Do not retry a potentially partially written TDMS segment.
            ctx["failed"]=True
            raise
        ctx["journaled"]=False
        with self.lock:self.health["written"]+=len(rows)
        rows.clear()
    def flush_critical(self,ctx):
        ctx["ring"].flush()
        if ctx["ring"].capacity_exceeded:
            self.metric(critical_warning="Critical retention shorter than one hour: increase max MB or interval")
    def finish(self,kind):
        ctx=self.reg if kind=="regular" else self.crit
        if ctx is None:return
        if kind=="regular":
            try:self.flush_regular(ctx)
            finally:
                if ctx["journal"]:ctx["journal"].close()
                self.reg=None
        else:
            self.flush_critical(ctx);ctx["ring"].close();self.crit=None
            return
        meta={"id":ctx["id"],"kind":kind,"serial":ctx["test"]["serial"] if ctx["test"] else None,
              "repeat":ctx["test"]["repeat_no"] if ctx["test"] else None,
              "files":[p.name for p in sorted(ctx["folder"].glob("*.tdms"))]}
        write_manifest(ctx["folder"]/"manifest.json",meta)
    def sample(self,item):
        t,wall,s,test=item
        on=s.get("sequence_on")
        valid=s.get("log_telegram_valid",s.get("connected",False))
        if not valid or on not in (True,False):
            # A link outage is not a confirmed sequence OFF. Preserve the last
            # valid data immediately, without fabricating a PLC sample.
            if self.crit:
                if not self.crit["gap"]:
                    self.flush_critical(self.crit);self.crit["gap"]=True
                if self.crit["due"] is not None and t>=self.crit["due"]:
                    self.finish("critical")
            if self.reg and self.reg["due"] is not None and t>=self.reg["due"]:
                self.finish("regular")
            self.update_health()
            return
        if on:
            if self.reg and test and (self.reg["test"].get("id")!=test.get("id") or self.reg["test"]["serial"]!=test["serial"] or self.reg["test"]["repeat_no"]!=test["repeat_no"]):
                self.finish("regular")
            if self.reg and self.reg["due"] is not None:
                if test and self.reg["test"].get("id")==test.get("id") and self.reg["test"]["serial"]==test["serial"] and self.reg["test"]["repeat_no"]==test["repeat_no"]:
                    self.reg["due"]=None
                else:self.finish("regular")
            if self.crit:self.crit["due"]=None
            if self.crit is None and self.settings.value["critical"]["enabled"]:
                self.crit=self.new("critical",t,None,wall)
            if test and self.reg is None and self.settings.value["regular"]["enabled"]:
                self.reg=self.new("regular",t,test)
        if not on and self.previous:
            for ctx in (self.reg,self.crit):
                if ctx:ctx["due"]=t+ctx["cfg"]["post_sec"]
        self.previous=on
        if self.crit and self.crit["due"] is not None and t>=self.crit["due"]:
            self.finish("critical")
        if self.crit:
            year=datetime.fromtimestamp(wall,IST).strftime("%Y")
            if self.crit["path"].stem!=year:
                due=self.crit["due"]
                self.finish("critical")
                self.crit=self.new("critical",t,None,wall)
                self.crit["due"]=due
        columns=None
        for kind,ctx in (("regular",self.reg),("critical",self.crit)):
            if not ctx or ctx.get("failed"):continue
            if kind=="regular" and ctx["due"] is not None and t>=ctx["due"]:
                self.finish(kind);continue
            fault_edge=False
            if kind=="critical":
                faults=tuple(sorted(x for x in s.get("faults",[]) if x not in (-1,0)))
                fault_edge=bool(faults and faults!=ctx["faults"])
                ctx["faults"]=faults
                if ctx["gap"]:
                    ctx["gap"]=False;fault_edge=True
            if not fault_edge and t-ctx["last"]<ctx["cfg"]["interval_ms"]/1000:continue
            ctx["last"]=t
            if columns is None:columns=telemetry_columns(s)
            if not columns:continue
            if kind=="critical":
                ctx["ring"].append(wall,columns)
                if fault_edge or t-ctx["checkpoint"]>=30:
                    ctx["checkpoint"]=t;self.flush_critical(ctx)
                continue
            if "channels" not in ctx:
                ctx["channels"]=tuple(columns)
                # Recovery must use the schema that was captured at run start.
                write_manifest(ctx["folder"]/"recording-state.json",{"kind":"regular","test":ctx["test"],
                    "max_mb":ctx["cfg"]["max_mb"],"filename":ctx["path"].name,"channels":list(ctx["channels"])})
            if set(columns)-set(ctx["channels"]):
                raise ValueError("Regular log schema changed during recording")
            ctx["rows"].append((wall,*(columns.get(k,math.nan) for k in ctx["channels"])))
            if len(ctx["rows"])>=128 or t-ctx["checkpoint"]>=2:
                self.flush_regular(ctx);ctx["checkpoint"]=t
        self.update_health()
    def update_health(self):
        self.metric(state="error" if self.status()["error"] else "recording" if self.reg or self.crit else "idle",
                    regular=str(self.reg["path"].name) if self.reg else None,
                    critical=str(self.crit["path"].name) if self.crit else None,
                    critical_samples=self.crit["ring"].count if self.crit else 0)
    def run(self):
        while True:
            item=self.queue.get()
            if item is None:
                self.queue.task_done();break
            try:self.sample(item)
            except Exception as exc:self.metric(error=type(exc).__name__+": "+str(exc),state="error")
            finally:self.queue.task_done()
        for kind in ("regular","critical"):
            try:self.finish(kind)
            except Exception as exc:self.metric(error=str(exc),state="error")
    def close(self):
        self.queue.put(None,timeout=10);self.thread.join(timeout=30)
        if self.thread.is_alive():raise RuntimeError("Datalogger did not stop")
