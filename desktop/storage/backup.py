"""Verified portable logical backups of relational master, fault and performance records.

One dashboard DB worker owns the source. Remote backup uses a consistent
transaction and includes every referenced shard. Restore is offline, empty
target only, and never deletes or overwrites a database.
"""
import hashlib
import json
import re
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path
from sqlalchemy import select, insert, func

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE master(id TEXT PRIMARY KEY,request TEXT NOT NULL UNIQUE,serial TEXT NOT NULL,
 repeat_no INTEGER NOT NULL,part TEXT,model TEXT,operator TEXT,shift TEXT,started TEXT,ended TEXT,variant TEXT,UNIQUE(serial,repeat_no));
CREATE TABLE legacy_report(request TEXT PRIMARY KEY,test_id TEXT NOT NULL REFERENCES master(id),captured TEXT,payload TEXT NOT NULL);
CREATE TABLE fault(id TEXT PRIMARY KEY,fault_id INTEGER NOT NULL,captured TEXT,payload TEXT NOT NULL);
CREATE TABLE gp_reference(request TEXT PRIMARY KEY,test_id TEXT NOT NULL REFERENCES master(id),database_name TEXT NOT NULL,captured TEXT NOT NULL);
CREATE TABLE gp_report(request TEXT PRIMARY KEY REFERENCES gp_reference(request),test_id TEXT NOT NULL REFERENCES master(id),
 captured TEXT,payload TEXT NOT NULL,database_name TEXT NOT NULL);
"""
TABLES=("master","legacy_report","fault","gp_reference","gp_report")
INSERTS={
 "master":"INSERT INTO master VALUES(:id,:request,:serial,:repeat_no,:part,:model,:operator,:shift,:started,:ended,:variant)",
 "legacy_report":"INSERT INTO legacy_report VALUES(:request,:test_id,:captured,:payload)",
 "fault":"INSERT INTO fault VALUES(:id,:fault_id,:captured,:payload)",
 "gp_reference":"INSERT INTO gp_reference VALUES(:request,:test_id,:database_name,:captured)",
 "gp_report":"INSERT INTO gp_report VALUES(:request,:test_id,:captured,:payload,:database_name)"
}
READS={
 "master":"SELECT * FROM master ORDER BY id",
 "legacy_report":"SELECT * FROM legacy_report ORDER BY request",
 "fault":"SELECT * FROM fault ORDER BY id",
 "gp_reference":"SELECT * FROM gp_reference ORDER BY request",
 "gp_report":"SELECT * FROM gp_report ORDER BY request"
}

def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):h.update(block)
    return h.hexdigest()

def verify_db(db):
    if db.execute("PRAGMA integrity_check").fetchone()[0]!="ok" or db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Backup database integrity failure")
    if db.execute("""SELECT 1 FROM gp_reference r LEFT JOIN gp_report p ON r.request=p.request
        WHERE p.request IS NULL OR p.test_id<>r.test_id OR p.database_name<>r.database_name OR p.captured<>r.captured LIMIT 1""").fetchone():
        raise ValueError("Missing or mismatched performance reference")
    if db.execute("SELECT 1 FROM gp_report p LEFT JOIN gp_reference r ON p.request=r.request WHERE r.request IS NULL LIMIT 1").fetchone():
        raise ValueError("Unreferenced performance row")
    if db.execute("SELECT 1 FROM legacy_report l JOIN gp_reference r ON l.request=r.request LIMIT 1").fetchone():
        raise ValueError("Duplicate legacy and performance request")
    for (name,) in db.execute("SELECT DISTINCT database_name FROM gp_reference"):
        if not re.fullmatch(r"general_performance_[1-9][0-9]{0,5}_[0-9]{4}",name):
            raise ValueError("Invalid performance database name")
    counts={}
    for name in TABLES:
        cursor=db.execute(READS[name])
        count=0
        for row in cursor:
            if name in ("legacy_report","fault","gp_report"):
                payload=row["payload"] if isinstance(row,sqlite3.Row) else row[3]
                if not isinstance(json.loads(payload),dict):raise ValueError("Invalid backup payload")
            count+=1
        counts[name]=count
    return counts

def open_archive(folder):
    path=Path(folder)/"snapshot.sqlite"
    metadata=json.loads((path.parent/"manifest.json").read_text(encoding="utf8"))
    if metadata.get("version") not in (1,2) or metadata.get("sha256")!=digest(path):
        raise ValueError("Backup checksum or version mismatch")
    return path,metadata

def verify_archive(folder):
    path,metadata=open_archive(folder)
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        db.row_factory=sqlite3.Row
        counts=verify_db(db)
    if counts!=metadata["counts"]:raise ValueError("Backup row count mismatch")
    return counts

def backup_relational(store,root):
    """Create a new archive atomically; never replace an existing backup."""
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    ident=uuid.uuid4().hex;stage=root/("."+ident+".pending");stage.mkdir()
    path=stage/"snapshot.sqlite"
    dialect=store.engine.dialect.name
    isolation={"mysql":"REPEATABLE READ","mssql":"SERIALIZABLE"}.get(dialect)
    try:
        with closing(sqlite3.connect(path)) as db:
            db.row_factory=sqlite3.Row;db.executescript(SCHEMA)
            with store.engine.connect() as conn:
                if isolation:conn=conn.execution_options(isolation_level=isolation)
                with conn.begin():
                    def copy(table,name,extra=None,stmt=None):
                        result=conn.execution_options(yield_per=512).execute(stmt if stmt is not None else select(table))
                        try:
                            for batch in result.mappings().partitions(512):
                                db.executemany(INSERTS[name],[{**({"variant":None} if name=="master" else {}),**dict(row),**(extra or {})} for row in batch])
                        finally:result.close()
                    copy(store.master,"master");copy(store.reports,"legacy_report");copy(store.faults,"fault")
                    if store.rollover:
                        ref=store.rollover.refs
                        copy(ref,"gp_reference")
                        names=[r[0] for r in db.execute("SELECT DISTINCT database_name FROM gp_reference")]
                        for name in names:
                            table=store.rollover.table(name)
                            # Shards can contain other projects' rows; export only
                            # those referenced by this master's registry.
                            stmt=select(table).join(ref,table.c.request==ref.c.request).where(ref.c.database_name==name)
                            copy(table,"gp_report",{"database_name":name},stmt)
            db.commit();counts=verify_db(db)
        manifest={"version":2,"backend":dialect,"counts":counts,"sha256":digest(path)}
        (stage/"manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf8")
        verify_archive(stage)
        stage.replace(root/ident)
        return ident
    except Exception:
        # Keep incomplete archive for diagnosis, never publish it as valid.
        raise

def restore_relational(store,folder):
    """Offline restore into a fresh, empty master and empty referenced shards."""
    verify_archive(folder)
    path,_=open_archive(folder)
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        db.row_factory=sqlite3.Row
        names=[r[0] for r in db.execute("SELECT DISTINCT database_name FROM gp_reference")]
        if names and store.rollover is None:
            raise ValueError("Target does not support performance shards")
        core=[(store.master,"master"),(store.reports,"legacy_report"),(store.faults,"fault")]
        if store.rollover:core.append((store.rollover.refs,"gp_reference"))
        with store.engine.connect() as conn:
            for table,_ in core:
                if conn.execute(select(func.count()).select_from(table)).scalar_one():
                    raise ValueError("Restore target must be empty")
        shards={name:store.rollover.table(name,create=True) for name in names}
        with store.engine.begin() as conn:
            for table,_ in core:
                if conn.execute(select(func.count()).select_from(table)).scalar_one():
                    raise ValueError("Restore target must be empty")
            for table in shards.values():
                if conn.execute(select(func.count()).select_from(table)).scalar_one():
                    raise ValueError("Restore shard must be empty")
            def restore_rows(table,cursor,exclude=()):
                while batch:=cursor.fetchmany(512):
                    conn.execute(insert(table),[{k:r[k] for k in r.keys() if k not in exclude} for r in batch])
            for table,name in core:restore_rows(table,db.execute(READS[name]))
            for name,table in shards.items():
                restore_rows(table,db.execute("SELECT * FROM gp_report WHERE database_name=? ORDER BY request",(name,)),("database_name",))
    return verify_archive(folder)
