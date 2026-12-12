"""Independent TDMS writer: one worker owns files, state and the critical ring."""
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from queue import Queue, Full
from threading import Thread, Lock
from time import monotonic
import json
import math
import re
import uuid
import numpy as np
from nptdms import TdmsWriter, ChannelObject
from .logger_journal import RecordingJournal, UNITS
from .log_recovery import recover_logs, write_manifest
from ..configuration.shifts import IST

CHANNELS=("speed","torque","pressure","temperature","power","step","bench_status","pc_command")
def safe_serial(serial):
    return re.sub(r"[^A-Za-z0-9_.-]","_",serial)[:80].strip(".") or "component"

def write_samples(path,rows,mode="w"):
    """Write one complete TDMS segment; preserve acquisition time as epoch seconds."""
    if not rows:return
    with TdmsWriter(path,mode=mode) as w:
        w.write_segment([ChannelObject("Data",k,np.asarray([r[i] for r in rows],dtype=np.float64),properties={"unit_string":"s since epoch" if k=="timestamp" else UNITS.get(k,"")})
                         for i,k in enumerate(("timestamp",)+CHANNELS)])

class LoggingEngine:
    def __init__(self,root,settings):
        self.root=Path(root)
        self.settings=settings
        self.queue=Queue(maxsize=1024)
        self.lock=Lock()
        self.health={"state":"idle","dropped":0,"written":0,"error":None,"regular":None,"critical":None}
        self.reg=None;self.crit=None;self.previous=False
        self.health["recovery"]=recover_logs(self.root,CHANNELS,write_samples)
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
    def new(self,kind,t,test):
        cfg=dict(self.settings.value[kind])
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
        if p.exists() and p.stat().st_size+len(rows)*1024>ctx["cfg"]["max_mb"]*1024**2:
            ctx["segment"]+=1;p=ctx["folder"]/(ctx["name"]+"_Part%03d.tdms"%ctx["segment"]);ctx["path"]=p
        # Persist the batch before TDMS writing. Keep the journal for recovery.
        # A failed TDMS write leaves a durable record and an explicit error.
        if ctx["journal"] is None:
            ctx["journal"]=RecordingJournal(ctx["folder"]/"recording.sqlite",CHANNELS,{"test":ctx["test"],"kind":"regular"})
        if not ctx["journaled"]:
            ctx["journal"].append(rows)
            ctx["journaled"]=True
        try:
            write_samples(p,rows,"a" if p.exists() else "w")
        except Exception:
            # Do not retry a potentially partially written TDMS segment.
            ctx["failed"]=True
            raise
        ctx["journaled"]=False
        with self.lock:self.health["written"]+=len(rows)
        rows.clear()
    def flush_critical(self,ctx):
        if not ctx["rows"]:return
        temp=ctx["folder"]/"checkpoint.tmp"
        write_samples(temp,ctx["rows"])
        if temp.stat().st_size>ctx["cfg"]["max_mb"]*1024**2:
            temp.unlink();raise RuntimeError("Critical capacity exceeded")
        temp.replace(ctx["path"])
    def finish(self,kind):
        ctx=self.reg if kind=="regular" else self.crit
        if ctx is None:return
        if kind=="regular":
            try:self.flush_regular(ctx)
            finally:
                if ctx["journal"]:ctx["journal"].close()
                self.reg=None
        else:self.flush_critical(ctx);self.crit=None
        meta={"id":ctx["id"],"kind":kind,"serial":ctx["test"]["serial"] if ctx["test"] else None,
              "repeat":ctx["test"]["repeat_no"] if ctx["test"] else None,
              "files":[p.name for p in sorted(ctx["folder"].glob("*.tdms"))]}
        write_manifest(ctx["folder"]/"manifest.json",meta)
    def sample(self,item):
        t,wall,s,test=item
        on=s.get("sequence_on",False)
        if on and not self.previous:
            self.finish("regular");self.finish("critical")
            if self.settings.value["critical"]["enabled"]:self.crit=self.new("critical",t,test)
        if on and test and self.reg is None and self.settings.value["regular"]["enabled"]:
            self.reg=self.new("regular",t,test)
        if self.crit and test and self.crit["test"] is None:
            self.crit["test"]=test
            write_manifest(self.crit["folder"]/"recording-state.json",{"kind":"critical","test":test,"max_mb":self.crit["cfg"]["max_mb"],"filename":self.crit["path"].name})
        if not on and self.previous:
            for ctx in (self.reg,self.crit):
                if ctx:ctx["due"]=t+ctx["cfg"]["post_sec"]
        self.previous=on
        for kind,ctx in (("regular",self.reg),("critical",self.crit)):
            if not ctx or ctx.get("failed"):continue
            if kind=="critical":
                while ctx["rows"] and ctx["rows"][0][0]<wall-3600:ctx["rows"].popleft()
            if ctx["due"] is not None and t>=ctx["due"]:
                self.finish(kind);continue
            if not s.get("connected") or t-ctx["last"]<ctx["cfg"]["interval_ms"]/1000:continue
            ctx["last"]=t
            def numeric(k):
                value=s.get(k)
                return float(value) if type(value) in (int,float) and math.isfinite(value) else float("nan")
            ctx["rows"].append((wall,*(numeric(k) for k in CHANNELS)))
            if kind=="regular" and (len(ctx["rows"])>=128 or t-ctx["checkpoint"]>=2):
                self.flush_regular(ctx);ctx["checkpoint"]=t
            if kind=="critical" and t-ctx["checkpoint"]>=30:
                self.flush_critical(ctx);ctx["checkpoint"]=t
        self.metric(state="error" if self.status()["error"] else "recording" if self.reg or self.crit else "idle",
                    regular=str(self.reg["path"].name) if self.reg else None,
                    critical=str(self.crit["path"].name) if self.crit else None,
                    critical_samples=len(self.crit["rows"]) if self.crit else 0)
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
