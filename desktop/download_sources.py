"""Admin-configured local file sources; parse without executing formulas or macros."""
import json
from pathlib import Path
from zipfile import ZipFile
from io import BytesIO
from openpyxl import load_workbook

GROUPS=("calibration","setup","profile","trip_limits")
LIMIT=4*1024*1024

def validate_sources(value, recipes):
    if not isinstance(value,dict) or set(value)-set(recipes):
        raise ValueError("Unknown profile in source configuration")
    for name,groups in value.items():
        if not isinstance(groups,dict) or set(groups)-set(GROUPS):
            raise ValueError("Unknown source group")
        for path in groups.values():
            if not isinstance(path,str) or len(path)>2048 or "\x00" in path:
                raise ValueError("Invalid source path")
            if path and (not Path(path).is_absolute() or Path(path).suffix.lower() not in (".json",".xlsx")):
                raise ValueError("Use an absolute PC path to a JSON or XLSX file")
    return value

def load_sources(path,recipes):
    return validate_sources(json.loads(path.read_text(encoding="utf8")),recipes) if path.exists() else {}

def save_sources(path,value,recipes):
    validate_sources(value,recipes)
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(value,indent=2),encoding="utf8");temp.replace(path)
    return value

def read_source(path):
    p=Path(path)
    with p.open("rb") as stream:
        data=stream.read(LIMIT+1)
    if len(data)>LIMIT:raise ValueError("Source file exceeds 4 MB")
    if p.suffix.lower()==".json":
        value=json.loads(data.decode("utf-8-sig"))
    else:
        with ZipFile(BytesIO(data)) as z:
            if len(z.infolist())>100 or sum(i.file_size for i in z.infolist())>32*1024*1024:
                raise ValueError("Source workbook expansion limit exceeded")
        book=load_workbook(BytesIO(data),read_only=True,data_only=False)
        try:
            ws=book["Values"]
            if (ws.max_row or 0)>10001 or ws.max_column!=2:raise ValueError("Invalid Values sheet dimensions")
            rows=ws.iter_rows();header=next(rows,())
            if tuple(c.value for c in header)!=("source","value_json"):raise ValueError("Expected source and value_json columns")
            value={}
            for cells in rows:
                if all(c.value is None for c in cells):continue
                key,raw=(c.value for c in cells)
                if any(c.data_type=="f" for c in cells) or not isinstance(key,str) or not key.strip() or key in value:
                    raise ValueError("Invalid, duplicate or formula source")
                value[key]=json.loads(raw) if isinstance(raw,str) else raw
        finally:book.close()
    if not isinstance(value,(dict,list,int,float,bool,str)):raise ValueError("Invalid source data")
    json.dumps(value,allow_nan=False)
    return value

def retrieve(recipe,paths,groups):
    result=dict(recipe)
    for group in groups:
        if group not in GROUPS:raise ValueError("Unknown download group")
        path=paths.get(group)
        if path:
            try:result[group]=read_source(path)
            except Exception as exc:raise ValueError(f"{group}: cannot retrieve or parse configured source ({type(exc).__name__})") from exc
    return result
