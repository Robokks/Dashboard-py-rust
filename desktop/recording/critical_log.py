"""One component-independent, rolling TDMS checkpoint per calendar year."""
from contextlib import closing
import json
import sqlite3
import math
import hashlib
from pathlib import Path

import numpy as np
from nptdms import ChannelObject, TdmsFile, TdmsWriter

from .log_recovery import write_manifest

RETENTION_SECONDS = 3600


def numeric(value):
    if type(value) in (bool, int, float) and math.isfinite(value):
        return float(value)
    return math.nan


def telemetry_columns(snapshot):
    """Flatten configured values and every acquired word, without synthetic signals."""
    values = {}
    def flatten(name, value):
        if isinstance(value, (tuple, list)):
            for i, v in enumerate(value):
                flatten(f"{name}[{i}]", v)
        else:
            values[name] = numeric(value)

    for name, value in snapshot.get("telegram_values", snapshot.get("mapped_tags", {})).items():
        flatten("Telegram: " + name, value)
    for key, label in (("telegram", "Telegram raw"), ("fault", "Fault raw")):
        words = snapshot.get(key + "_words", ())
        start = snapshot.get(key + "_start")
        count = snapshot.get(key + "_count", len(words))
        for i in range(count):
            address = f"D{int(start[1:])+i}" if start else f"word[{i}]"
            values[f"{label}: {address}"] = numeric(words[i] if i < len(words) else None)
    for kind in ("DI", "DO"):
        for row in snapshot.get("digital_io", {}).get(kind, ()):
            values[f"{kind}: {row['name']} ({row['address']})"] = numeric(
                row.get("value") if row.get("quality") == "good" else None)
        for addr, value in snapshot.get("digital_raw", {}).get(kind, {}).items():
            values[f"{kind} raw: {addr}"] = numeric(value)
    return values


def critical_id(path):
    return "critical-" + hashlib.sha256(str(path).encode("utf8")).hexdigest()[:24]


class CriticalRing:
    """Disk-backed ring. Every committed sample survives application termination.

    TDMS export streams bounded batches into a sibling temporary file, then
    atomically replaces the previous complete checkpoint. SQLite is internal
    recovery state, not an additional operator recording.
    """
    def __init__(self, path, max_mb):
        self.path = Path(path)
        self.max_bytes = max_mb * 1024**2
        self.journal = self.path.with_suffix(".critical.sqlite3")
        self.db = sqlite3.connect(self.journal)
        self.capacity_exceeded = False
        try:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.execute("PRAGMA wal_autocheckpoint=256")
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS schemas(id INTEGER PRIMARY KEY, names TEXT UNIQUE NOT NULL);
                CREATE TABLE IF NOT EXISTS samples(id INTEGER PRIMARY KEY, stamp REAL NOT NULL,
                    schema_id INTEGER NOT NULL, payload BLOB NOT NULL);
                CREATE INDEX IF NOT EXISTS sample_time ON samples(stamp);
                CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            self.schema_cache = {tuple(json.loads(names)): sid for sid,names in self.db.execute("SELECT id,names FROM schemas")}
            self.names = dict.fromkeys(k for schema in self.schema_cache for k in schema)
            if self._meta("initialized") is None:
                # Import an existing complete yearly TDMS if no journal existed.
                with self.db:
                    if self.path.exists():
                        with TdmsFile.open(self.path) as f:
                            group=f["Data"]
                            schema=tuple(c.name for c in group.channels() if c.name!="timestamp")
                            sid=self._schema_id(schema)
                            size=len(group["timestamp"])
                            if any(len(group[k])!=size for k in schema):raise ValueError("Unaligned critical checkpoint")
                            block=max(1,min(2048,4*1024**2//max(8,8*len(schema))))
                            for i in range(0,size,block):
                                end=min(size,i+block)
                                stamps=group["timestamp"][i:end]
                                matrix=np.column_stack([group[k][i:end] for k in schema]).astype("<f8",copy=False)
                                self.db.executemany("INSERT INTO samples(stamp,schema_id,payload) VALUES(?,?,?)",
                                    ((float(stamp),sid,row.tobytes()) for stamp,row in zip(stamps,matrix)))
                    self._set_meta("initialized","1")
            self.count,self.last_stamp=self.db.execute("SELECT count(*),max(stamp) FROM samples").fetchone()
            with self.db:self._set_meta("max_mb",str(max_mb))
        except Exception:
            self.db.close()
            raise

    def _meta(self,key):
        row=self.db.execute("SELECT value FROM meta WHERE key=?",(key,)).fetchone()
        return row[0] if row else None

    def _set_meta(self,key,value):
        self.db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",(key,value))

    def _schema_id(self,schema):
        if schema not in self.schema_cache:
            row=self.db.execute("INSERT INTO schemas(names) VALUES(?)",(json.dumps(schema),))
            self.schema_cache[schema]=row.lastrowid
            self.names.update(dict.fromkeys(schema))
        return self.schema_cache[schema]

    def append(self,stamp,values):
        if not math.isfinite(stamp) or (self.last_stamp is not None and stamp<self.last_stamp):
            raise ValueError("Critical acquisition clock moved backwards or invalid timestamp")
        schema=tuple(values)
        payload=np.fromiter(values.values(),dtype="<f8").tobytes()
        # The insert and retention deletes commit together; a power loss never
        # exposes half a sample or trims the previous window without its replacement.
        try:
            with self.db:
                sid=self._schema_id(schema)
                self.db.execute("INSERT INTO samples(stamp,schema_id,payload) VALUES(?,?,?)",(stamp,sid,payload))
                removed=self.db.execute("DELETE FROM samples WHERE stamp<?",(stamp-RETENTION_SECONDS,)).rowcount
                count=self.count+1-removed
                limit=max(1,int(self.max_bytes*.85)//(8*(1+len(self.names))))
                if count>limit:
                    self.db.execute("DELETE FROM samples WHERE id IN (SELECT id FROM samples ORDER BY id LIMIT ?)",(count-limit,))
                    count=limit
                    self.capacity_exceeded=True
                self._set_meta("dirty","1")
            self.count=count;self.last_stamp=stamp
        except Exception:
            # A rolled-back schema insertion must not remain in the cache.
            self.schema_cache={tuple(json.loads(n)):sid for sid,n in self.db.execute("SELECT id,names FROM schemas")}
            self.names=dict.fromkeys(k for schema in self.schema_cache for k in schema)
            raise

    def flush(self):
        if not self.count:return
        if self._meta("dirty")!="1" and self.path.exists() and self.path.with_suffix(".critical.json").exists():return
        schemas={sid:schema for schema,sid in self.schema_cache.items()}
        active={r[0] for r in self.db.execute("SELECT DISTINCT schema_id FROM samples")}
        names=tuple(dict.fromkeys(k for sid,schema in schemas.items() if sid in active for k in schema))
        positions={k:i for i,k in enumerate(names)}
        indexes={sid:[positions[k] for k in schema] for sid,schema in schemas.items() if sid in active}
        block=max(1,min(4096,4*1024**2//max(8,8*(len(names)+1))))
        temp=self.path.with_suffix(".checkpoint.tmp")
        try:
            cursor=self.db.execute("SELECT stamp,schema_id,payload FROM samples ORDER BY id")
            with TdmsWriter(temp,mode="w") as writer:
                while batch:=cursor.fetchmany(block):
                    matrix=np.full((len(batch),len(names)),np.nan)
                    stamps=np.empty(len(batch))
                    for i,(stamp,sid,payload) in enumerate(batch):
                        stamps[i]=stamp
                        matrix[i,indexes[sid]]=np.frombuffer(payload,dtype="<f8")
                    writer.write_segment([ChannelObject("Data","timestamp",stamps,
                        properties={"unit_string":"s since epoch"}),
                        *(ChannelObject("Data",k,matrix[:,i].copy()) for i,k in enumerate(names))])
            if temp.stat().st_size>self.max_bytes:
                raise RuntimeError("Critical capacity exceeded; increase max MB or interval")
            # Flush file content before replacement; the committed SQLite journal
            # remains authoritative even if the system loses power during rename.
            import os
            with temp.open("r+b") as f:os.fsync(f.fileno())
            temp.replace(self.path)
            write_manifest(self.path.with_suffix(".critical.json"),{
                "id":critical_id(self.path.resolve()),"kind":"critical","serial":None,
                "repeat":None,"files":[self.path.name],"date":self.path.stem,
                "retention_seconds":RETENTION_SECONDS})
            with self.db:self._set_meta("dirty","0")
        finally:
            if temp.exists():temp.unlink()

    def close(self):
        self.db.close()


def recover_critical_logs(root):
    """Rebuild a dirty yearly file even if the machine is currently idle."""
    results=[]
    for journal in Path(root).glob("*/[0-9][0-9][0-9][0-9].critical.sqlite3"):
        try:
            with closing(sqlite3.connect(journal)) as db:
                meta=dict(db.execute("SELECT key,value FROM meta"))
            path=journal.with_name(journal.name.split(".")[0]+".tdms")
            if meta.get("dirty")!="1" and path.exists() and path.with_suffix(".critical.json").exists():continue
            with closing(CriticalRing(path,int(meta.get("max_mb","100")))) as ring:
                ring.flush()
            results.append({"id":path.stem,"kind":"critical","status":"recovered"})
        except Exception as exc:
            results.append({"id":journal.name,"kind":"critical","status":"failed","error":str(exc)})
    return results
