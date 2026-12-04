"""Per-project fault catalog loaded once, then looked up from memory.

CSV or XLSX import is an idle engineering operation; no fault poll opens a file.
"""
import csv
import json
import re
from io import BytesIO,StringIO
from zipfile import ZipFile
from openpyxl import load_workbook
from pathlib import Path

MAX_BYTES=4*1024*1024
MAX_ROWS=10000
ALIASES={"id":{"id","faultid","faultno","faultnumber","faultcode"},
         "name":{"name","faultname","faultdescription","description"},
         "cause":{"cause","causes","reason"},
         "remedy":{"remedy","remedies","solution","action","correctiveaction"}}

def key(value):return re.sub(r"[^a-z0-9]","",str(value).lower())

def parse_rows(rows):
    it=iter(rows);headers=next(it,None)
    if not headers:raise ValueError("Empty fault catalog")
    indices={}
    for field,aliases in ALIASES.items():
        found=[i for i,h in enumerate(headers) if key(h) in aliases]
        if len(found)!=1:raise ValueError("Missing or duplicate fault column: "+field)
        indices[field]=found[0]
    result={}
    for values in it:
        if all(v is None or str(v).strip()=="" for v in values):continue
        if len(result)>=MAX_ROWS:raise ValueError("Fault catalog exceeds row limit")
        def value(field):
            i=indices[field]
            return values[i] if i<len(values) else None
        raw=value("id")
        if isinstance(raw,bool) or raw is None or not re.fullmatch(r"-?[0-9]+",str(raw).strip()):
            raise ValueError("Invalid fault ID")
        ident=int(raw)
        if ident==-1 or not -32768<=ident<=32767 or str(ident) in result:
            raise ValueError("Invalid or duplicate signed fault ID")
        row={}
        for field in ("name","cause","remedy"):
            v=value(field);text="" if v is None else str(v).strip()
            if not text or len(text)>4096:raise ValueError("Fault "+field+" is missing or too long")
            row[field]=text
        result[str(ident)]=row
    if not result:raise ValueError("Fault catalog contains no records")
    return result

def import_catalog(data,kind):
    if len(data)>MAX_BYTES:raise ValueError("Fault catalog too large")
    if kind=="csv":
        return parse_rows(csv.reader(StringIO(data.decode("utf-8-sig"))))
    if kind!="xlsx":raise ValueError("Use CSV or XLSX")
    with ZipFile(BytesIO(data)) as archive:
        if len(archive.infolist())>100 or sum(i.file_size for i in archive.infolist())>32*1024*1024:
            raise ValueError("Workbook expansion limit exceeded")
    book=load_workbook(BytesIO(data),read_only=True,data_only=False)
    try:
        sheet=next((s for s in book.worksheets if key(s.title) in ("faultlist","faultcatalog")),book.active)
        def rows():
            for cells in sheet.iter_rows():
                if any(c.data_type=="f" for c in cells):raise ValueError("Formula cells not supported")
                yield tuple(c.value for c in cells)
        return parse_rows(rows())
    finally:book.close()

class FaultCatalog:
    def __init__(self,root,defaults):
        self.path=Path(root)/"fault-catalog.json"
        self.value=json.loads(self.path.read_text(encoding="utf8")) if self.path.exists() else defaults.copy()

    def save(self,value):
        temp=self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(value,indent=2,ensure_ascii=False),encoding="utf8")
        temp.replace(self.path);self.value=value

    def active(self,ids):
        return [{"id":i,**self.value.get(str(i),{"name":"Unknown fault","cause":"Not configured","remedy":"Not configured"})} for i in sorted(set(ids)-{-1})]
