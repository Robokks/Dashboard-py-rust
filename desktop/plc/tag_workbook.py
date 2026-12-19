"""Versioned Excel tag mapping. Simulator allows only virtual address namespaces."""
from io import BytesIO
from openpyxl import Workbook,load_workbook
import re
from zipfile import ZipFile
SHEETS=("Telegram","SystemSetup","Calibration","Report","Fault","Recipe","PCWrite")
FIELDS=("name","address","type","count","source")
TYPES={"real","integer","boolean","string"}
def validate_tags(rows):
    if not isinstance(rows,list) or len(rows)>10000:raise ValueError("Invalid tag list")
    seen=set()
    for r in rows:
        if r["sheet"] not in SHEETS or not isinstance(r["name"],str) or not r["name"].strip() or not re.fullmatch(r"SIM\.[A-Za-z0-9_.]+",r["address"]):
            raise ValueError("Invalid simulator tag")
        if r["type"] not in TYPES or type(r["count"]) is not int or not 1<=r["count"]<=10000:raise ValueError("Invalid type/count")
        key=(r["sheet"],r["name"])
        if key in seen:raise ValueError("Duplicate tag")
        seen.add(key)
    return rows
def export_tags(rows):
    book=Workbook();book.remove(book.active)
    for name in SHEETS:
        ws=book.create_sheet(name);ws.append(FIELDS)
        for row in rows:
            if row["sheet"]==name:
                for i,k in enumerate(FIELDS,1):
                    cell=ws.cell(ws.max_row+1 if i==1 else ws.max_row,i,row.get(k,""))
                    if isinstance(cell.value,str):cell.data_type="s"
        ws.freeze_panes="A2"
    out=BytesIO();book.save(out);return out.getvalue()
def import_tags(data):
    if len(data)>4*1024*1024:raise ValueError("Workbook exceeds 4 MB")
    with ZipFile(BytesIO(data)) as archive:
        if len(archive.infolist())>100 or sum(item.file_size for item in archive.infolist())>32*1024*1024:
            raise ValueError("Workbook expansion limit exceeded")
    book=load_workbook(BytesIO(data),read_only=True,data_only=False)
    rows=[]
    try:
        for name in SHEETS:
            if name not in book.sheetnames:raise ValueError("Missing sheet "+name)
            it=book[name].iter_rows(values_only=False)
            if tuple(c.value for c in next(it))!=FIELDS:raise ValueError("Incorrect headers: "+name)
            for cells in it:
                if len(rows)>=10000:raise ValueError("Too many tags")
                if all(c.value is None for c in cells):continue
                if any(c.data_type=="f" for c in cells):raise ValueError("Formula cells not supported")
                r=dict(zip(FIELDS,(c.value for c in cells)));r["sheet"]=name;r["source"]=r["source"] or ""
                rows.append(r)
    finally:book.close()
    return validate_tags(rows)
