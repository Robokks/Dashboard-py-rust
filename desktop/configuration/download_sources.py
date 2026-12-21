"""Admin-configured local file sources; parse without executing formulas or macros."""
import json
import csv
from io import StringIO
from pathlib import Path
from zipfile import ZipFile
from io import BytesIO
from openpyxl import load_workbook

GROUPS=("calibration","setup","profile","trip_limits")
SOURCE_GROUPS=(*GROUPS,"setup_trip")
LIMIT=4*1024*1024

def validate_sources(value, recipes):
    if not isinstance(value,dict) or set(value)-set(recipes):
        raise ValueError("Unknown profile in source configuration")
    for name,groups in value.items():
        if not isinstance(groups,dict) or set(groups)-set(SOURCE_GROUPS):
            raise ValueError("Unknown source group")
        for group,path in groups.items():
            if not isinstance(path,str) or len(path)>2048 or "\x00" in path:
                raise ValueError("Invalid source path")
            extensions=(".json",".xlsx",".csv",".xls") if group in ("calibration","setup") else (".json",".xlsx",".csv")
            if group=="setup_trip":extensions=(*extensions,".dat",".dtlg","")
            if path and (not Path(path).is_absolute() or Path(path).suffix.lower() not in extensions):
                raise ValueError("Use an absolute PC path to CSV, JSON or XLSX; calibration and miscellaneous setup also accept LabVIEW XLS text")
        if groups.get("setup_trip") and (groups.get("setup") or groups.get("trip_limits")):
            raise ValueError("Use either combined setup/trip source or legacy separate sources")
    return value

def load_sources(path,recipes):
    csv_path=path.with_suffix(".csv")
    if csv_path.exists():
        value={}
        with csv_path.open(encoding="utf-8-sig",newline="") as stream:
            reader=csv.DictReader(stream)
            if reader.fieldnames!=["profile","group","path"]:raise ValueError("Invalid source configuration CSV")
            for row in reader:
                if None in row or any(v is None for v in row.values()):raise ValueError("Invalid source configuration row")
                name,group,source=(row[k] for k in reader.fieldnames)
                # Escaped spreadsheet-sensitive profile names are stored reversibly.
                if name.startswith("'"):name=name[1:]
                groups=value.setdefault(name,{})
                if group in groups:raise ValueError("Duplicate source configuration row")
                groups[group]=source
    elif path.exists():
        value=json.loads(path.read_text(encoding="utf8"))
    else:return {}
    # Obsolete empty legacy rows carry no source and must not break profile deletion.
    value={name:groups for name,groups in value.items() if name in recipes or any(groups.values())}
    return validate_sources(value,recipes)

def save_sources(path,value,recipes):
    validate_sources(value,recipes)
    csv_path=path.with_suffix(".csv")
    temp=csv_path.with_suffix(".tmp")
    with temp.open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.writer(stream);writer.writerow(["profile","group","path"])
        for name,groups in value.items():
            for group,source in groups.items():
                writer.writerow(["'"+name if name.startswith(("=","+","-","@","'")) else name,group,source])
    temp.replace(csv_path)
    return value

def read_source(path):
    p=Path(path)
    with p.open("rb") as stream:
        data=stream.read(LIMIT+1)
    if len(data)>LIMIT:raise ValueError("Source file exceeds 4 MB")
    if p.suffix.lower()==".json":
        value=json.loads(data.decode("utf-8-sig"))
    elif p.suffix.lower()==".csv":
        reader=csv.DictReader(StringIO(data.decode("utf-8-sig"),newline=""))
        if reader.fieldnames not in (["source","value_json"],["group","source","value_json"]):
            raise ValueError("Expected source,value_json or group,source,value_json columns")
        value={}
        for row in reader:
            if None in row or any(v is None for v in row.values()):raise ValueError("Invalid source row")
            key=row["source"]
            if not key.strip():raise ValueError("Empty source")
            target=value
            if "group" in row:
                group=row["group"]
                if group not in ("setup","trip_limits"):raise ValueError("Unknown combined source group")
                target=value.setdefault(group,{})
            if key in target:raise ValueError("Duplicate source: "+key)
            target[key]=json.loads(row["value_json"])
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

def retrieve(recipe,paths,groups,calibration_mapping=None):
    result=dict(recipe)
    combined=None
    legacy_misc=bool(paths.get("setup") and Path(paths["setup"]).suffix.lower()==".xls")
    if legacy_misc and "trip_limits" in groups and not paths.get("trip_limits"):
        raise ValueError("Select an explicit fault limits file (CSV, JSON or XLSX); no default trip limits will be substituted")
    if paths.get("setup_trip") and any(g in ("setup","trip_limits") for g in groups):
        try:
            source=Path(paths["setup_trip"])
            with source.open("rb") as stream:is_dtlg=stream.read(4)==b"DTLG"
            if is_dtlg:
                from .dtlg_setup import read,mapped_values
                if calibration_mapping is None:raise ValueError("Active PLC setup and trip mapping required")
                combined=mapped_values(read(source),calibration_mapping,groups=tuple(g for g in groups if g in ("setup","trip_limits")))
            else:combined=read_source(source)
            if not isinstance(combined,dict) or not set(groups).intersection(("setup","trip_limits"))<=set(combined):
                raise ValueError("Combined file requires setup and trip_limits sections")
        except Exception as exc:raise ValueError(f"Cannot retrieve combined setup/trip file: {exc}") from exc
    for group in groups:
        if group not in GROUPS:raise ValueError("Unknown download group")
        if combined is not None and group in ("setup","trip_limits"):
            result[group]=combined[group]
            continue
        path=paths.get(group)
        if path:
            try:
                if group=="calibration" and Path(path).suffix.lower()==".xls":
                    from .legacy_calibration import read,mapped_values
                    if calibration_mapping is None:raise ValueError("Active Calibration tag map required")
                    result[group],_=mapped_values(read(path),calibration_mapping)
                elif group=="setup" and Path(path).suffix.lower()==".xls":
                    from .legacy_setup import read,mapped_values
                    if calibration_mapping is None:raise ValueError("Active SystemSetup tag map required")
                    result[group],_=mapped_values(read(path),calibration_mapping)
                else:
                    result[group]=read_source(path)
                    if group=="trip_limits" and legacy_misc:
                        fields=[r for r in (calibration_mapping or {}).get("rows",[]) if r["sheet"]=="TripLimits"]
                        expected={r["source"] or r["name"] for r in fields}
                        if not expected or not isinstance(result[group],dict) or set(result[group])!=expected:
                            raise ValueError("Fault limits source keys must exactly match the active TripLimits tag map")
            except ValueError as exc:raise ValueError(f"{group}: cannot retrieve or parse configured source: {exc}") from exc
            except Exception as exc:raise ValueError(f"{group}: cannot retrieve or parse configured source ({type(exc).__name__})") from exc
    return result
