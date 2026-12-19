"""One component-independent, rolling TDMS checkpoint per calendar year."""
from contextlib import closing
import json
import sqlite3
import math
import hashlib
import os
import shutil
import uuid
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


def invalidate_index(path):
    # NI readers can create this cache. It describes the old file offsets
    # and must never be reused after a rolling checkpoint replaces the data.
    Path(str(path)+ "_index").unlink(missing_ok=True)


def checkpoint_digest(path):
    digest=hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda:f.read(1024**2),b""):
            digest.update(block)
    return digest.hexdigest()


def validate_checkpoint(path, expected_count=None, expected_names=None):
    """Check complete segments, aligned channel lengths and readable data."""
    with TdmsFile.open(path) as f:
        if f.file_status.incomplete_final_segment:
            raise ValueError("Incomplete critical TDMS segment")
        group=f["Data"]
        names={c.name for c in group.channels()}
        if expected_names is not None and names!=set(expected_names)|{"timestamp"}:
            raise ValueError("Unexpected critical TDMS channel schema")
        size=len(group["timestamp"])
        if not size or (expected_count is not None and size!=expected_count):
            raise ValueError("Unexpected critical TDMS sample count")
        if any(len(c)!=size for c in group.channels()):
            raise ValueError("Unaligned critical TDMS channels")
        # Stream the raw segments rather than loading the entire file in RAM.
        counts=dict.fromkeys(names,0)
        for chunk in f.data_chunks():
            for channel in chunk["Data"].channels():
                data=channel[:]
                counts[channel.name]+=len(data)
                if channel.name=="timestamp" and not np.isfinite(data).all():
                    raise ValueError("Invalid critical TDMS timestamps")
        if any(n!=size for n in counts.values()):
            raise ValueError("Truncated critical TDMS channel data")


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
                        invalidate_index(self.path)
                        validate_checkpoint(self.path)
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

    def flush(self, force=False):
        if not self.count:return
        if not force and self._meta("dirty")!="1" and self.path.exists() and self.path.with_suffix(".critical.json").exists():return
        schemas={sid:schema for schema,sid in self.schema_cache.items()}
        active={r[0] for r in self.db.execute("SELECT DISTINCT schema_id FROM samples")}
        names=tuple(dict.fromkeys(k for sid,schema in schemas.items() if sid in active for k in schema))
        positions={k:i for i,k in enumerate(names)}
        indexes={sid:[positions[k] for k in schema] for sid,schema in schemas.items() if sid in active}
        block=max(1,min(4096,4*1024**2//max(8,8*(len(names)+1))))
        temp=self.path.with_suffix(".checkpoint.tmp")
        # Mark even a clean-file rebuild dirty before touching the checkpoint.
        with self.db:self._set_meta("dirty","1")
        try:
            invalidate_index(temp)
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
            with temp.open("r+b") as f:os.fsync(f.fileno())
            validate_checkpoint(temp,self.count,names)
            digest=checkpoint_digest(temp)
            # If an external reader locks the index on Windows, fail without
            # replacing the previous file. The committed journal remains dirty.
            invalidate_index(self.path)
            temp.replace(self.path)
            invalidate_index(self.path)
            write_manifest(self.path.with_suffix(".critical.json"),{
                "id":critical_id(self.path.resolve()),"kind":"critical","serial":None,
                "repeat":None,"files":[self.path.name],"date":self.path.stem,
                "retention_seconds":RETENTION_SECONDS})
            with self.db:
                self._set_meta("checkpoint_sha256",digest)
                self._set_meta("dirty","0")
        finally:
            if temp.exists():temp.unlink()
            invalidate_index(temp)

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
            dirty=meta.get("dirty")=="1"
            backup=None
            with closing(CriticalRing(path,int(meta.get("max_mb","100")))) as ring:
                if path.exists():
                    invalidate_index(path)
                    try:
                        validate_checkpoint(path,None if dirty else ring.count)
                        if not dirty and meta.get("checkpoint_sha256") and checkpoint_digest(path)!=meta["checkpoint_sha256"]:
                            raise ValueError("Critical checkpoint checksum mismatch")
                    except Exception:
                        # Keep the original for investigation/manual recovery.
                        # Never replace an unreadable file with an empty journal.
                        if not ring.count:raise
                        backup=path.with_name(path.name+".corrupt-"+uuid.uuid4().hex)
                        shutil.copy2(path,backup)
                    else:
                        if not dirty and path.with_suffix(".critical.json").exists():
                            if not meta.get("checkpoint_sha256"):
                                with ring.db:ring._set_meta("checkpoint_sha256",checkpoint_digest(path))
                            continue
                if not ring.count:
                    if not path.exists():continue # Empty, unstarted journal.
                    raise ValueError("No committed critical samples available for recovery")
                ring.flush(force=True)
            result={"id":path.stem,"kind":"critical","status":"recovered"}
            if backup:result["original_backup"]=backup.name
            results.append(result)
        except Exception as exc:
            results.append({"id":journal.name,"kind":"critical","status":"failed","error":str(exc)})
    return results
