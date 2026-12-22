"""Local SQLite simulation store. Production MySQL is not implemented here."""
import sqlite3,json,uuid
from contextlib import closing
from pathlib import Path
from datetime import datetime,timezone
def now():return datetime.now(timezone.utc).isoformat()
class Store:
    def __init__(self,path,rollover_bytes=1024**3,year=None,*,read_only=False):
        self.root=Path(path).parent;self.rollover_bytes=rollover_bytes;self.year=year or (lambda:datetime.now().year)
        self.read_only=read_only
        self.db=sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True) if read_only else sqlite3.connect(path)
        self.db.row_factory=sqlite3.Row
        if read_only:
            self.db.execute("PRAGMA query_only=ON")
            self.has_variant=any(r[1]=="variant" for r in self.db.execute("PRAGMA table_info(master)"))
            return
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS master(id TEXT PRIMARY KEY, request TEXT UNIQUE, serial TEXT, repeat_no INTEGER, part TEXT, model TEXT, operator TEXT, shift TEXT, started TEXT, ended TEXT, UNIQUE(serial,repeat_no));
        CREATE TABLE IF NOT EXISTS report(request TEXT PRIMARY KEY, test_id TEXT, captured TEXT, payload TEXT);
        CREATE TABLE IF NOT EXISTS gp_reference(request TEXT PRIMARY KEY, test_id TEXT NOT NULL, database_name TEXT NOT NULL, captured TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS idx_gp_test ON gp_reference(test_id,captured);
        CREATE TABLE IF NOT EXISTS fault(id INTEGER PRIMARY KEY, fault_id INTEGER, captured TEXT, payload TEXT);
        CREATE TABLE IF NOT EXISTS fault_lifecycle(event_id INTEGER PRIMARY KEY, scope TEXT NOT NULL, fault_id INTEGER NOT NULL, cleared TEXT, uncertain INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS idx_fault_lifecycle_open ON fault_lifecycle(scope,cleared);
        """)
        if not any(r[1]=="variant" for r in self.db.execute("PRAGMA table_info(master)")):
            with self.db:self.db.execute("ALTER TABLE master ADD COLUMN variant TEXT")
        self.has_variant=True
    def register(self,key,serial,part,model,operator="Demo operator",shift="Demo",variant=None):
        """Allocate repeat and master record atomically; retries return the original record."""
        if not serial.strip():raise ValueError("serial required")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row=self.db.execute("SELECT * FROM master WHERE request=?",(key,)).fetchone()
            if row:
                if (row["serial"],row["part"],row["model"],row["variant"])!=(serial,part,model,variant):raise ValueError("Request data mismatch")
                return dict(row)
            repeat=self.db.execute("SELECT COALESCE(MAX(repeat_no),-1)+1 FROM master WHERE serial=?",(serial,)).fetchone()[0]
            uid=uuid.uuid4().hex
            self.db.execute("INSERT INTO master(id,request,serial,repeat_no,part,model,operator,shift,started,ended,variant) VALUES(?,?,?,?,?,?,?,?,?,?,?)",(uid,key,serial,repeat,part,model,operator,shift,now(),None,variant))
            return dict(self.db.execute("SELECT * FROM master WHERE id=?",(uid,)).fetchone())
    def report(self,key,test_id,snapshot):
        """Persist one immutable snapshot; never reinsert on ACK retry."""
        existing=self.db.execute("SELECT test_id FROM gp_reference WHERE request=?",(key,)).fetchone()
        if existing:
            if existing[0]!=test_id:raise ValueError("Request collision")
            return
        year=self.year();prefix="general_performance_"
        names=[r[0] for r in self.db.execute("SELECT DISTINCT database_name FROM gp_reference") if r[0].endswith("_"+str(year))]
        number=max([int(n.split("_")[2]) for n in names],default=1)
        name=f"{prefix}{number}_{year}";path=self.root/(name+".sqlite")
        if path.exists() and path.stat().st_size>=self.rollover_bytes:
            number+=1;name=f"{prefix}{number}_{year}";path=self.root/(name+".sqlite")
        self.db.execute("ATTACH DATABASE ? AS gp",(str(path),))
        try:
            self.db.execute("CREATE TABLE IF NOT EXISTS gp.report(request TEXT PRIMARY KEY,test_id TEXT NOT NULL,captured TEXT NOT NULL,payload TEXT NOT NULL)")
            stamp=now()
            with self.db:
                self.db.execute("INSERT INTO gp.report VALUES(?,?,?,?)",(key,test_id,stamp,json.dumps(snapshot,allow_nan=False)))
                self.db.execute("INSERT INTO gp_reference VALUES(?,?,?,?)",(key,test_id,name,stamp))
        finally:self.db.execute("DETACH DATABASE gp")
    def fault(self,fid,snapshot):
        with self.db:self.db.execute("INSERT INTO fault(fault_id,captured,payload) VALUES(?,?,?)",(fid,now(),json.dumps(snapshot)))
    def sync_faults(self,scope,active,stamp,gap=False):
        """Reconcile only a verified PLC fault sample in one transaction."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            opened={row["fault_id"]:row["event_id"] for row in self.db.execute(
                "SELECT event_id,fault_id FROM fault_lifecycle WHERE scope=? AND cleared IS NULL",(scope,))}
            if gap:
                self.db.execute("UPDATE fault_lifecycle SET uncertain=1 WHERE scope=? AND cleared IS NULL",(scope,))
            for fid,event_id in opened.items():
                if fid not in active:
                    self.db.execute("UPDATE fault_lifecycle SET cleared=? WHERE event_id=?",(stamp,event_id))
            for fid,snapshot in active.items():
                if fid not in opened:
                    cur=self.db.execute("INSERT INTO fault(fault_id,captured,payload) VALUES(?,?,?)",(fid,stamp,json.dumps(snapshot,allow_nan=False)))
                    self.db.execute("INSERT INTO fault_lifecycle(event_id,scope,fault_id) VALUES(?,?,?)",(cur.lastrowid,scope,fid))
    def fault_history(self, start=None, end=None, limit=100, offset=0):
        return [dict(row) for row in self.db.execute(
            """SELECT f.id,f.fault_id,f.captured,f.payload,l.event_id AS tracked,l.cleared,l.uncertain
               FROM fault f LEFT JOIN fault_lifecycle l ON l.event_id=f.id
               WHERE (? IS NULL OR f.captured >= ?) AND (? IS NULL OR f.captured < ?)
               ORDER BY f.captured DESC,f.id DESC LIMIT ? OFFSET ?""",
            (start,start,end,end,limit,offset))]
    def end(self,uid):
        with self.db:self.db.execute("UPDATE master SET ended=? WHERE id=? AND ended IS NULL",(now(),uid))
    def interrupt_open(self):
        """Close abandoned simulator tests after acquiring the local project lock."""
        with self.db:
            return self.db.execute("UPDATE master SET ended=? WHERE ended IS NULL",(now(),)).rowcount
    def history(self):
        return [dict(x) for x in self.db.execute("SELECT * FROM master ORDER BY started DESC LIMIT 1000")]
    def report_history(self,filters):
        from datetime import date,datetime,time,timedelta,timezone
        from desktop.configuration.shifts import IST
        def boundary(k,offset):
            if k not in filters:return None
            return datetime.combine(date.fromisoformat(filters[k])+timedelta(days=offset),time.min,IST).astimezone(timezone.utc).isoformat()
        if filters.get("variant") and not self.has_variant:return []
        args=[]
        for k in ("serial","model","shift","operator","repeat_no"):
            v=filters.get(k);args.extend((v,v))
        for v in (boundary("from_date",0),boundary("to_date",1)):args.extend((v,v))
        variant=filters.get("variant")
        if self.has_variant:args.extend((variant,variant))
        variant_clause="AND (? IS NULL OR variant COLLATE NOCASE = ?)" if self.has_variant else ""
        rows=[dict(x) for x in self.db.execute(f"""
            SELECT * FROM master WHERE
            (? IS NULL OR serial COLLATE NOCASE = ?) AND
            (? IS NULL OR model COLLATE NOCASE = ?) AND
            (? IS NULL OR shift COLLATE NOCASE = ?) AND
            (? IS NULL OR operator COLLATE NOCASE = ?) AND
            (? IS NULL OR repeat_no = ?) AND
            (? IS NULL OR started >= ?) AND
            (? IS NULL OR started < ?)
            {variant_clause}
            ORDER BY started DESC,id LIMIT 10001
            """,args)]
        if len(rows)>10000:raise ValueError("More than 10000 tests match; narrow the date range")
        return rows
    def detail(self,uid):
        row=self.db.execute("SELECT * FROM master WHERE id=?",(uid,)).fetchone()
        if not row:return None
        out={"general":dict(row),"report":[json.loads(x[0]) for x in self.db.execute("SELECT payload FROM report WHERE test_id=? ORDER BY captured",(uid,))]}
        refs=self.db.execute("SELECT request,database_name FROM gp_reference WHERE test_id=? ORDER BY captured,request",(uid,)).fetchall()
        for ref in refs:
            name=ref["database_name"]
            import re
            if not re.fullmatch(r"general_performance_[1-9][0-9]*_[0-9]{4}",name):raise ValueError("Invalid reference")
            with closing(sqlite3.connect((self.root/(name+".sqlite")).resolve().as_uri()+"?mode=ro",uri=True)) as shard:
                payload=shard.execute("SELECT payload FROM report WHERE request=?",(ref["request"],)).fetchone()
                if not payload:raise RuntimeError("Missing performance record")
                out["report"].append(json.loads(payload[0]))
        out["general"]["performance_databases"]=sorted({ref["database_name"] for ref in refs})
        return out
    def close(self):self.db.close()
