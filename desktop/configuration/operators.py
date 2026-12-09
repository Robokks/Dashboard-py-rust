"""Production operator roster, independent of application login accounts."""
import json
from pathlib import Path
from threading import RLock

def validate(rows):
    if not isinstance(rows,list) or len(rows)>1000:raise ValueError("Configure at most 1000 operators")
    checked=[];ids=set()
    for row in rows:
        if not isinstance(row,dict) or set(row)!={"id","name"}:raise ValueError("Expected operator ID and name")
        values=[]
        for k,limit in (("id",32),("name",100)):
            v=row[k]
            if not isinstance(v,str) or not v.strip() or len(v.strip())>limit or any(ord(c)<32 for c in v):
                raise ValueError("Invalid operator "+k)
            values.append(v.strip())
        ident,name=values
        if ident.casefold() in ids:raise ValueError("Duplicate operator ID: "+ident)
        ids.add(ident.casefold());checked.append({"id":ident,"name":name})
    return checked

class OperatorRoster:
    def __init__(self,root):
        self.path=Path(root)/"operators.json"
        self.lock=RLock()
        self.rows=validate(json.loads(self.path.read_text(encoding="utf8"))) if self.path.exists() else []
    def list(self):
        with self.lock:return [r.copy() for r in self.rows]
    def get(self,ident):
        if not isinstance(ident,str):return None
        with self.lock:return next((r.copy() for r in self.rows if r["id"]==ident),None)
    def save(self,rows):
        checked=validate(rows)
        with self.lock:
            temp=self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(checked,ensure_ascii=False,indent=2),encoding="utf8")
            temp.replace(self.path);self.rows=checked
        return self.list()

class OperatorSessions:
    """Server-side per-login selection; snapshots survive roster edits."""
    def __init__(self):
        self.lock=RLock();self.selections={}
    def select(self,token,operator):
        with self.lock:
            if token in self.selections:return None
            self.selections[token]=operator.copy()
            return operator.copy()
    def get(self,token):
        with self.lock:
            value=self.selections.get(token)
            return value.copy() if value else None
    def discard(self,token):
        with self.lock:self.selections.pop(token,None)
    def prune(self,accounts):
        with self.lock:
            for token in list(self.selections):
                if not accounts.identify(token):self.selections.pop(token,None)
