"""Report and TDMS retrieval. Exports are bounded and file IDs are resolved by manifest."""
from io import BytesIO
import json
import math
from pathlib import Path
import numpy as np
from nptdms import TdmsFile
from openpyxl import Workbook
from reportlab.pdfgen import canvas

def manifest_paths(root):
    root=Path(root)
    yield from root.glob("*/*/*/*/manifest.json")
    yield from root.glob("*/[0-9][0-9][0-9][0-9].critical.json")

def manifests(root):
    out=[]
    for p in manifest_paths(root):
        try:
            d=json.loads(p.read_text(encoding="utf8"))
            d["date"]=d.get("date",p.parent.parent.name);d["archived"]=p.relative_to(Path(root)).parts[0]=="Regular_Archive";out.append(d)
        except (OSError,ValueError):continue
    return sorted(out,key=lambda x:x["date"],reverse=True)

def tdms_view(root,ident,channels,start,count):
    if not 0<=start or not 1<=count<=100000:raise ValueError("Invalid sample range")
    files=[]
    for p in manifest_paths(root):
        if p.name=="manifest.json":
            if p.parent.name==ident:files.append(p)
        elif p.is_file():
            try:
                if json.loads(p.read_text(encoding="utf8")).get("id")==ident:files.append(p)
            except (OSError,ValueError):continue
    if len(files)!=1:raise ValueError("Unknown file ID")
    p=files[0];meta=json.loads(p.read_text(encoding="utf8"))
    rows=[];names=None;remaining=count;skip=start
    for name in meta["files"]:
        if Path(name).name!=name:raise ValueError("Invalid manifest path")
        file=(p.parent/name).resolve()
        if not file.is_relative_to(p.parent.resolve()) or not file.is_relative_to(Path(root).resolve()):
            raise ValueError("Recording file escapes recording directory")
        with TdmsFile.open(file) as f:
            group=f["Data"];available=[c.name for c in group.channels()]
            names=channels or available
            if any(k not in available for k in names):raise ValueError("Unknown channel")
            size=len(group["timestamp"])
            if skip>=size:skip-=size;continue
            n=min(remaining,size-skip)
            arrays=[[None if isinstance(v,float) and not math.isfinite(v) else v for v in group[k][skip:skip+n].tolist()] for k in names]
            rows.extend(map(list,zip(*arrays)));remaining-=n;skip=0
            if not remaining:break
    return {"channels":names or [],"rows":rows}

def excel(headers,rows):
    book=Workbook(write_only=True);sheet=book.create_sheet("Data");sheet.append(headers)
    for row in rows:
        # Prevent formula injection from external labels/serial numbers.
        sheet.append([("'"+v if isinstance(v,str) and v.lstrip(" \t\r\n\ufeff").startswith(("=","+","-","@")) else v) for v in row])
    b=BytesIO();book.save(b);return b.getvalue()

def report_rows(data):
    out=[["General",str(k),str(v) if v is not None else ""] for k,v in data["general"].items()]
    for i,r in enumerate(data["report"],1):
        out.extend([[str(i),str(k),str(v)] for k,v in r.items()])
    return out

def pdf(data):
    b=BytesIO();c=canvas.Canvas(b);y=800
    c.setFont("Helvetica-Bold",15);c.drawString(40,y,"Test report — simulator");y-=25
    c.setFont("Helvetica",9)
    for row in report_rows(data):
        if y<40:c.showPage();c.setFont("Helvetica",9);y=800
        text=" | ".join(row)
        for i in range(0,len(text),100):
            if y<40:c.showPage();c.setFont("Helvetica",9);y=800
            c.drawString(40,y,text[i:i+100]);y-=13
    c.save();return b.getvalue()
