"""Shared backend selection and connection validation. No credentials in saved JSON."""
import os
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from sqlalchemy.engine import make_url
from sqlalchemy import create_engine,text

DRIVERS={"mysql":"mysql+pymysql","mssql":"mssql+pyodbc"}
DEFAULT={"backend":"sqlite","rollover_mb":1024}
ACTIVE="database.json"
PENDING="database.pending.json"

def validate(config):
    if not isinstance(config,dict) or set(config)!={"backend","rollover_mb"}:
        raise ValueError("Expected database type and rollover size")
    if config["backend"] not in ("sqlite",*DRIVERS):
        raise ValueError("Unsupported database backend")
    if type(config["rollover_mb"]) is not int or not 1<=config["rollover_mb"]<=102400:
        raise ValueError("Rollover size must be 1–102400 MB")
    return dict(config)

def load(root,*,pending=False):
    root=Path(root)
    p=root/(PENDING if pending else ACTIVE)
    if p.exists():return validate(json.loads(p.read_text(encoding="utf8")))
    if pending:return None
    # Preserve pre-existing development/commissioning environment configuration.
    return validate({**DEFAULT,"backend":os.getenv("DASHBOARD_DB_BACKEND","sqlite").lower()})

def connection_url(backend,*,read_only=False):
    if backend not in DRIVERS:raise ValueError("Unsupported remote database backend")
    def read(key):
        raw=os.getenv(key)
        if not raw:raise ValueError(key+" must be configured securely")
        try:url=make_url(raw)
        except Exception:raise ValueError("Invalid database connection configuration") from None
        if url.drivername!=DRIVERS[backend]:raise ValueError("Database URL driver does not match selected backend")
        if not url.host or not url.database:raise ValueError("Configure database server and master database")
        return url
    writer=read("DASHBOARD_DATABASE_URL")
    if not read_only:return writer
    reader=read("DASHBOARD_REPORT_DATABASE_URL")
    port=3306 if backend=="mysql" else 1433
    def target(u):return (u.host.lower(),u.port or port,u.database)
    if target(reader)!=target(writer):raise ValueError("Report connection must target the selected master database")
    if reader.username==writer.username or not reader.username:
        raise ValueError("Configure a distinct SELECT-only report account")
    return reader

def describe(config):
    backend=config["backend"]
    info={"backend":backend,"rollover_mb":config["rollover_mb"],"server":None,"port":None,"database":None,"reader_configured":False}
    if backend!="sqlite":
        try:
            u=connection_url(backend)
            info.update(server=u.host,port=u.port or (3306 if backend=="mysql" else 1433),database=u.database)
            try:connection_url(backend,read_only=True);info["reader_configured"]=True
            except ValueError:pass
        except ValueError:pass
    return info

def probe(config,*,read_only=False,sqlite_path=None):
    config=validate(config)
    if config["backend"]=="sqlite":
        if sqlite_path is None:raise ValueError("Local database path required")
        path=Path(sqlite_path)
        try:
            if path.exists():
                with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as conn:
                    conn.execute("SELECT 1").fetchone()
                    if conn.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise RuntimeError("Local database integrity check failed")
            else:
                # Test directory write access without creating the production database.
                from tempfile import TemporaryFile
                with TemporaryFile(dir=path.parent):pass
        except (sqlite3.Error,OSError):raise RuntimeError("Local database unavailable") from None
        return
    url=connection_url(config["backend"],read_only=read_only)
    engine=None
    try:
        engine=create_engine(url,pool_pre_ping=True,hide_parameters=True,
            connect_args={"connect_timeout":5} if config["backend"]=="mysql" else {"timeout":5})
        with engine.connect() as conn:conn.execute(text("SELECT 1")).scalar_one()
    except Exception:raise RuntimeError("Database connection test failed; check network, driver and credentials") from None
    finally:
        if engine is not None:engine.dispose()

def stage(root,config):
    config=validate(config)
    root=Path(root);p=root/PENDING;temp=root/(PENDING+".tmp")
    temp.write_text(json.dumps(config,indent=2),encoding="utf8")
    temp.replace(p)
    return config

def activate(root,expected):
    root=Path(root)
    if load(root,pending=True)!=expected:raise RuntimeError("Pending database configuration changed")
    (root/PENDING).replace(root/ACTIVE)
