"""Local SQLite simulation store. Production MySQL is not implemented here."""
import sqlite3,json,uuid
from datetime import datetime,timezone
def now():return datetime.now(timezone.utc).isoformat()
class Store:
    def __init__(self,path):
        self.db=sqlite3.connect(path)
        self.db.row_factory=sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS master(id TEXT PRIMARY KEY, request TEXT UNIQUE, serial TEXT, repeat_no INTEGER, part TEXT, model TEXT, operator TEXT, shift TEXT, started TEXT, ended TEXT, UNIQUE(serial,repeat_no));
        CREATE TABLE IF NOT EXISTS report(request TEXT PRIMARY KEY, test_id TEXT, captured TEXT, payload TEXT);
        CREATE TABLE IF NOT EXISTS fault(id INTEGER PRIMARY KEY, fault_id INTEGER, captured TEXT, payload TEXT);
        """)
    def register(self,key,serial,part,model,operator="Demo operator",shift="Demo"):
        """Allocate repeat and master record atomically; retries return the original record."""
        if not serial.strip():raise ValueError("serial required")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row=self.db.execute("SELECT * FROM master WHERE request=?",(key,)).fetchone()
            if row:
                if (row["serial"],row["part"],row["model"])!=(serial,part,model):raise ValueError("Request data mismatch")
                return dict(row)
            repeat=self.db.execute("SELECT COALESCE(MAX(repeat_no),-1)+1 FROM master WHERE serial=?",(serial,)).fetchone()[0]
            uid=uuid.uuid4().hex
            self.db.execute("INSERT INTO master VALUES(?,?,?,?,?,?,?,?,?,?)",(uid,key,serial,repeat,part,model,operator,shift,now(),None))
            return dict(self.db.execute("SELECT * FROM master WHERE id=?",(uid,)).fetchone())
    def report(self,key,test_id,snapshot):
        """Persist one immutable snapshot; never reinsert on ACK retry."""
        with self.db:self.db.execute("INSERT OR IGNORE INTO report VALUES(?,?,?,?)",(key,test_id,now(),json.dumps(snapshot)))
    def fault(self,fid,snapshot):
        with self.db:self.db.execute("INSERT INTO fault(fault_id,captured,payload) VALUES(?,?,?)",(fid,now(),json.dumps(snapshot)))
    def end(self,uid):
        with self.db:self.db.execute("UPDATE master SET ended=? WHERE id=? AND ended IS NULL",(now(),uid))
    def history(self):
        return [dict(x) for x in self.db.execute("SELECT * FROM master ORDER BY started DESC LIMIT 1000")]
    def detail(self,uid):
        row=self.db.execute("SELECT * FROM master WHERE id=?",(uid,)).fetchone()
        return None if not row else {"general":dict(row),"report":[json.loads(x[0]) for x in self.db.execute("SELECT payload FROM report WHERE test_id=? ORDER BY captured",(uid,))]}
    def close(self):self.db.close()
