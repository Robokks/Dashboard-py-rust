"""Reconstruct interrupted regular TDMS archives from the committed SQLite journal.

Original TDMS files and journals are retained. An atomic manifest exposes only
the recovered files after complete reconstruction. Critical recovery can expose
only the last completed checkpoint; data after that checkpoint is unavailable.
"""
from pathlib import Path
from contextlib import closing
from datetime import datetime
from itertools import groupby
import json
import math
import re
import sqlite3

def write_manifest(path,value):
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(value,allow_nan=False,indent=2),encoding="utf8")
    temp.replace(path)

def journal_batches(path,channels):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        sessions=db.execute("SELECT id,metadata FROM sessions").fetchall()
        if len(sessions)!=1:raise ValueError("Expected one recording session")
        sid,metadata=sessions[0]
        rows=db.execute("SELECT sequence,timestamp,channel_id,quality,value_json FROM samples WHERE session_id=? ORDER BY sequence,channel_id",(sid,))
        batch=[];expected=1
        for seq,items in groupby(rows,key=lambda r:r[0]):
            if seq!=expected:raise ValueError("Missing recording sequence")
            expected+=1;values={};stamp=None
            for _,time,channel,quality,raw in items:
                if channel in values or (stamp is not None and stamp!=time):
                    raise ValueError("Duplicate channel or unaligned timestamp")
                stamp=time;v=json.loads(raw)
                if quality=="Good" and (type(v) not in (int,float) or not math.isfinite(v)):
                    raise ValueError("Invalid recorded sample")
                values[channel]=float(v) if quality=="Good" else float("nan")
            if set(values)!=set(channels):raise ValueError("Incomplete recording row")
            batch.append((datetime.fromisoformat(stamp).timestamp(),*(values[k] for k in channels)))
            if len(batch)==128:
                yield json.loads(metadata),batch;batch=[]
        if batch:yield json.loads(metadata),batch

def recover_logs(root,channels,write_samples):
    from nptdms import TdmsFile
    root=Path(root)
    results=[]
    for folder in root.glob("*/*/*/*"):
        if not folder.is_dir() or not re.fullmatch(r"[0-9a-f]{32}",folder.name) or (folder/"manifest.json").exists():continue
        state_path=folder/"recording-state.json"
        journal=folder/"recording.sqlite"
        if not state_path.exists() and not journal.exists():continue
        try:
            state=json.loads(state_path.read_text(encoding="utf8")) if state_path.exists() else {}
            kind=state.get("kind","regular" if journal.exists() else "")
            test=state.get("test");max_mb=state.get("max_mb",100)
            if type(max_mb) is not int or not 1<=max_mb<=4096:raise ValueError("Invalid recovery file limit")
            paths=[]
            if kind=="regular":
                # Reuse deterministic recovered names only; original segments are untouched.
                part=0;path=None
                stored_channels=state.get("channels",list(channels))
                if (not isinstance(stored_channels,list) or not stored_channels or
                    any(not isinstance(k,str) or not k or k=="timestamp" for k in stored_channels)
                    or len(set(stored_channels))!=len(stored_channels)):
                    raise ValueError("Invalid recovery channel schema")
                dynamic="channels" in state
                def write_batch(path,batch,mode):
                    if dynamic:write_samples(path,batch,mode,tuple(stored_channels))
                    else:write_samples(path,batch,mode)
                for metadata,batch in journal_batches(journal,stored_channels):
                    test=metadata.get("test") or test
                    if path is None or path.stat().st_size+len(batch)*max(1024,8*(len(stored_channels)+1))>max_mb*1024**2:
                        part+=1;path=folder/f"Recovered_Part{part:03d}.tdms"
                        write_batch(path,batch,"w");paths.append(path.name)
                    else:write_batch(path,batch,"a")
                if not paths:raise ValueError("No committed samples available")
            elif kind=="critical":
                name=state.get("filename","Critical.tdms")
                if not isinstance(name,str) or Path(name).name!=name or not name.endswith(".tdms"):raise ValueError("Invalid checkpoint filename")
                path=folder/name
                with TdmsFile.open(path) as file:
                    group=file["Data"]
                    if not len(group["timestamp"]) or any(len(group[k])!=len(group["timestamp"]) for k in channels):
                        raise ValueError("Invalid checkpoint")
                paths=[path.name]
            else:raise ValueError("Unknown interrupted log type")
            write_manifest(folder/"manifest.json",{"id":folder.name,"kind":kind,
                "serial":test.get("serial") if test else None,"repeat":test.get("repeat_no") if test else None,
                "files":paths,"recovered":True,"recovery_note":"Committed journal samples only" if kind=="regular" else "Last completed critical checkpoint only"})
            results.append({"id":folder.name,"status":"recovered","kind":kind})
        except Exception as exc:
            results.append({"id":folder.name,"status":"failed","error":type(exc).__name__+": "+str(exc)})
    return results
