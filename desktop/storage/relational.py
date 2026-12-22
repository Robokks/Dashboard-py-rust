"""Portable SQLAlchemy repository for simulator testing against MySQL or SQL Server.
Uses pre-created database; creates prototype tables only. Production migrations,
rollover, audit and backups require separate qualification.
"""
import json
import uuid
from sqlalchemy import (create_engine, MetaData, Table, Column, Unicode, UnicodeText,
                        Integer, UniqueConstraint, select, insert, update, func, inspect, text)
from sqlalchemy.exc import IntegrityError
from desktop.store import now

class RelationalStore:
    def __init__(self, url, *, read_only=False, rollover_bytes=1024**3):
        self.engine = create_engine(url, pool_pre_ping=True, hide_parameters=True)
        m = MetaData()
        self.master = Table("dashboard_master", m,
            Column("id",Unicode(32),primary_key=True),
            Column("request",Unicode(128),nullable=False,unique=True),
            Column("serial",Unicode(100),nullable=False),
            Column("repeat_no",Integer,nullable=False),
            Column("part",Unicode(100)),Column("model",Unicode(100)),Column("variant",Unicode(100)),
            Column("operator",Unicode(100)),Column("shift",Unicode(32)),
            Column("started",Unicode(40)),Column("ended",Unicode(40)),
            UniqueConstraint("serial","repeat_no",name="uq_dashboard_serial_repeat"))
        self.reports = Table("dashboard_report",m,
            Column("request",Unicode(128),primary_key=True),
            Column("test_id",Unicode(32),nullable=False,index=True),
            Column("captured",Unicode(40)),Column("payload",UnicodeText,nullable=False))
        self.faults = Table("dashboard_fault",m,
            Column("id",Unicode(32),primary_key=True),
            Column("fault_id",Integer,nullable=False),
            Column("captured",Unicode(40)),Column("payload",UnicodeText,nullable=False))
        self.fault_lifecycle=Table("dashboard_fault_lifecycle",m,
            Column("event_id",Unicode(32),primary_key=True),Column("scope",Unicode(128),nullable=False,index=True),
            Column("fault_id",Integer,nullable=False),Column("cleared",Unicode(40)),
            Column("uncertain",Integer,nullable=False,default=0))
        try:
            if not read_only:m.create_all(self.engine)
            has_variant=any(c["name"]=="variant" for c in inspect(self.engine).get_columns("dashboard_master"))
            if not has_variant:
                if read_only:
                    self.master=Table("dashboard_master",MetaData(),autoload_with=self.engine)
                else:
                    dtype="NVARCHAR(100)" if self.engine.dialect.name=="mssql" else "VARCHAR(100)"
                    with self.engine.begin() as c:c.execute(text("ALTER TABLE dashboard_master ADD variant "+dtype+" NULL"))

            self.rollover=None
            if self.engine.dialect.name in ('mysql','mssql'):
                from .rollover import RemoteRollover
                self.rollover=RemoteRollover(self.engine,limit=rollover_bytes,read_only=read_only)
        except Exception:
            self.engine.dispose()
            raise

    def register(self,key,serial,part,model,operator="Demo operator",shift="Demo",variant=None):
        """Use unique constraints + bounded retry on competing repeat allocations."""
        if not serial.strip() or max(len(serial),len(part),len(model)) > 100:
            raise ValueError("Invalid component identification")
        t=self.master
        for attempt in range(5):
            try:
                with self.engine.begin() as c:
                    row=c.execute(select(t).where(t.c.request==key)).mappings().first()
                    if row:
                        if (row["serial"],row["part"],row["model"],row["variant"]) != (serial,part,model,variant):
                            raise ValueError("Request key already bound to different data")
                        return dict(row)
                    repeat=c.execute(select(func.coalesce(func.max(t.c.repeat_no),-1)).where(t.c.serial==serial)).scalar_one()+1
                    result=dict(id=uuid.uuid4().hex,request=key,serial=serial,repeat_no=repeat,part=part,model=model,variant=variant,operator=operator,shift=shift,started=now(),ended=None)
                    c.execute(insert(t).values(**result))
                    return result
            except IntegrityError:
                if attempt==4:
                    raise RuntimeError("Concurrent repeat allocation conflict") from None
        raise RuntimeError("Repeat allocation failed")

    def report(self,key,test_id,snapshot):
        """Commit one snapshot; recover duplicate request without replacing payload."""
        if self.rollover:return self.rollover.report(key,test_id,snapshot)
        t=self.reports
        try:
            with self.engine.begin() as c:
                c.execute(insert(t).values(request=key,test_id=test_id,captured=now(),payload=json.dumps(snapshot,allow_nan=False)))
        except IntegrityError:
            with self.engine.connect() as c:
                existing=c.execute(select(t.c.test_id).where(t.c.request==key)).scalar_one_or_none()
            if existing!=test_id:
                raise RuntimeError("Report request collision") from None

    def fault(self,fid,snapshot):
        with self.engine.begin() as c:
            c.execute(insert(self.faults).values(id=uuid.uuid4().hex,fault_id=fid,captured=now(),payload=json.dumps(snapshot,allow_nan=False)))

    def sync_faults(self,scope,active,stamp,gap=False):
        t=self.fault_lifecycle;f=self.faults
        with self.engine.begin() as c:
            opened={row["fault_id"]:row["event_id"] for row in c.execute(
                select(t.c.fault_id,t.c.event_id).where(t.c.scope==scope,t.c.cleared.is_(None))).mappings()}
            if gap:c.execute(update(t).where(t.c.scope==scope,t.c.cleared.is_(None)).values(uncertain=1))
            for fid,event_id in opened.items():
                if fid not in active:c.execute(update(t).where(t.c.event_id==event_id).values(cleared=stamp))
            for fid,snapshot in active.items():
                if fid not in opened:
                    event_id=uuid.uuid4().hex
                    c.execute(insert(f).values(id=event_id,fault_id=fid,captured=stamp,payload=json.dumps(snapshot,allow_nan=False)))
                    c.execute(insert(t).values(event_id=event_id,scope=scope,fault_id=fid,uncertain=0))

    def fault_history(self, start=None, end=None, limit=100, offset=0):
        t=self.faults;l=self.fault_lifecycle
        query=select(t,l.c.event_id.label("tracked"),l.c.cleared,l.c.uncertain).select_from(t.outerjoin(l,t.c.id==l.c.event_id))
        if start is not None:query=query.where(t.c.captured>=start)
        if end is not None:query=query.where(t.c.captured<end)
        with self.engine.connect() as c:
            return [dict(row) for row in c.execute(query.order_by(t.c.captured.desc(),t.c.id.desc()).limit(limit).offset(offset)).mappings()]

    def end(self,uid):
        t=self.master
        with self.engine.begin() as c:
            c.execute(update(t).where(t.c.id==uid,t.c.ended.is_(None)).values(ended=now()))

    def history(self):
        with self.engine.connect() as c:
            return [dict(x) for x in c.execute(select(self.master).order_by(self.master.c.started.desc()).limit(1000)).mappings()]

    def report_statement(self,filters):
        from datetime import date,datetime,time,timedelta,timezone
        from desktop.configuration.shifts import IST
        t=self.master;query=select(t)
        if filters.get("variant"):
            query=query.where(func.lower(t.c.variant)==filters["variant"].lower()) if "variant" in t.c else query.where(False)
        for k in ("serial","model","shift","operator"):
            if k in filters:query=query.where(func.lower(t.c[k])==filters[k].lower())
        if "repeat_no" in filters:query=query.where(t.c.repeat_no==filters["repeat_no"])
        for k,offset in (("from_date",0),("to_date",1)):
            if k in filters:
                boundary=datetime.combine(date.fromisoformat(filters[k])+timedelta(days=offset),time.min,IST).astimezone(timezone.utc).isoformat()
                query=query.where(t.c.started>=boundary if k=="from_date" else t.c.started<boundary)
        return query.order_by(t.c.started.desc(),t.c.id).limit(10001)

    def report_history(self,filters):
        with self.engine.connect() as c:rows=[dict(x) for x in c.execute(self.report_statement(filters)).mappings()]
        if len(rows)>10000:raise ValueError("More than 10000 tests match; narrow the date range")
        return rows

    def detail(self,uid):
        with self.engine.connect() as c:
            row=c.execute(select(self.master).where(self.master.c.id==uid)).mappings().first()
            if row is None:
                return None
            t=self.reports
            result={"general":dict(row),"report":[json.loads(x) for x in c.execute(select(t.c.payload).where(t.c.test_id==uid).order_by(t.c.captured,t.c.request)).scalars()]}
        if self.rollover:
            records,refs=self.rollover.read(uid);result["report"].extend(records);result["general"]["performance_databases"]=sorted({r["database_name"] for r in refs})
        return result

    def close(self):
        self.engine.dispose()
