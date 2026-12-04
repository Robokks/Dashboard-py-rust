"""Database-per-year/size General Performance routing.

The master reference and event commit share one transaction on one server.
Database creation is idempotent and happens before the transaction. Only one
dashboard process may own a project database; multi-writer is not supported.
"""
import re
import json
from datetime import datetime
from sqlalchemy import MetaData, Table, Column, Unicode, UnicodeText, select, insert, text
from sqlalchemy.exc import IntegrityError
from desktop.store import now

def name_for(year,number):
    if not 2000<=year<=9999 or not 1<=number<=999999:raise ValueError("Invalid database identifier")
    return f"general_performance_{number}_{year}"

class RemoteRollover:
    def __init__(self,engine,limit=1024**3,year=None,*,read_only=False):
        self.engine=engine;self.limit=limit;self.year=year or (lambda:datetime.now().year)
        self.dialect=engine.dialect.name
        if self.dialect not in ("mysql","mssql"):raise ValueError("Unsupported server")
        m=MetaData()
        self.refs=Table("dashboard_gp_reference",m,Column("request",Unicode(128),primary_key=True),
                        Column("test_id",Unicode(32),nullable=False,index=True),
                        Column("database_name",Unicode(64),nullable=False),Column("captured",Unicode(40),nullable=False))
        if not read_only:m.create_all(engine)
        self.tables={}

    def size(self,name):
        with self.engine.connect() as c:
            if self.dialect=="mysql":
                return int(c.execute(text("SELECT COALESCE(SUM(data_length+index_length),0) FROM information_schema.tables WHERE table_schema=:n"),{"n":name}).scalar_one())
            return int(c.execute(text("SELECT COALESCE(SUM(CAST(size AS BIGINT)*8192),0) FROM sys.master_files WHERE database_id=DB_ID(:n) AND type=0"),{"n":name}).scalar_one())

    def table(self,name,create=False):
        if not re.fullmatch(r"general_performance_[1-9][0-9]{0,5}_[0-9]{4}",name):raise ValueError("Invalid database name")
        if name in self.tables:return self.tables[name]
        if create:
            with self.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
                if self.dialect=="mysql":c.exec_driver_sql("CREATE DATABASE IF NOT EXISTS `"+name+"`")
                elif c.execute(text("SELECT DB_ID(:n)"),{"n":name}).scalar_one() is None:c.exec_driver_sql("CREATE DATABASE ["+name+"]")
        schema=name if self.dialect=="mysql" else name+".dbo"
        table=Table("dashboard_report",MetaData(),Column("request",Unicode(128),primary_key=True),
                    Column("test_id",Unicode(32),nullable=False,index=True),
                    Column("captured",Unicode(40)),Column("payload",UnicodeText,nullable=False),schema=schema)
        if create:table.create(self.engine,checkfirst=True)
        self.tables[name]=table
        return table

    def report(self,key,test_id,snapshot):
        ref=self.refs
        with self.engine.connect() as c:
            existing=c.execute(select(ref).where(ref.c.request==key)).mappings().first()
            if existing:
                if existing["test_id"]!=test_id:raise ValueError("Request collision")
                return
            names=c.execute(select(ref.c.database_name).distinct()).scalars().all()
        year=self.year()
        numbers=[int(n.split("_")[2]) for n in names if re.fullmatch(r"general_performance_[1-9][0-9]{0,5}_"+str(year),n)]
        number=max(numbers,default=1);name=name_for(year,number)
        if numbers and self.size(name)>=self.limit:name=name_for(year,number+1)
        table=self.table(name,create=True);stamp=now()
        try:
            with self.engine.begin() as c:
                c.execute(insert(table).values(request=key,test_id=test_id,captured=stamp,payload=json.dumps(snapshot,allow_nan=False)))
                c.execute(insert(ref).values(request=key,test_id=test_id,database_name=name,captured=stamp))
        except IntegrityError:
            with self.engine.connect() as c:
                existing=c.execute(select(ref.c.test_id).where(ref.c.request==key)).scalar_one_or_none()
            if existing!=test_id:raise

    def read(self,test_id):
        with self.engine.connect() as c:
            refs=c.execute(select(self.refs).where(self.refs.c.test_id==test_id).order_by(self.refs.c.captured,self.refs.c.request)).mappings().all()
            out=[]
            for ref in refs:
                table=self.table(ref["database_name"])
                raw=c.execute(select(table.c.payload).where(table.c.request==ref["request"])).scalar_one()
                out.append(json.loads(raw))
            return out,[dict(r) for r in refs]
