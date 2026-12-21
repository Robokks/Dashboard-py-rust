"""LabVIEW tab-delimited miscellaneous parameter exports.
Independent column pairs may have different lengths. Explicit arrays use the configured count.
DTLG binary records are not accepted by this text reader.
"""
import csv
import math
import re
from io import StringIO
from pathlib import Path
from .dtlg_setup import AvailableValues

KEYS=("misc_bool","misc_int","misc_real","misc_dint")
HEADER=tuple(h for kind in ("BOOL","INT","REAL","DINT") for h in (f"MISC {kind} PARAMETER NAMES",f"MISC {kind} DATA"))
LIMIT=4*1024*1024

def parse(data):
    if len(data)>LIMIT:raise ValueError("Miscellaneous XLS exceeds 4 MB")
    if data.startswith(b"DTLG"):raise ValueError("LabVIEW binary datalog requires verified cluster type definition; export fault limits separately")
    try:text=data.decode("utf-16" if data.startswith((b"\xff\xfe",b"\xfe\xff")) else "utf-8-sig")
    except UnicodeError as exc:raise ValueError("Expected tab-delimited miscellaneous XLS text") from exc
    reader=csv.reader(StringIO(text,newline=""),delimiter="\t",strict=True)
    if tuple(x.strip().upper() for x in next(reader,[]))!=HEADER:
        raise ValueError("Expected eight original MISC BOOL/INT/REAL/DINT columns")
    result={k:[] for k in KEYS};ended=set()
    for line,row in enumerate(reader,2):
        if not any(x.strip() for x in row):continue
        if len(row)!=8:raise ValueError(f"Row {line}: expected 8 columns")
        for i,key in enumerate(KEYS):
            name,raw=(x.strip() for x in row[2*i:2*i+2])
            if not name and not raw:
                ended.add(key);continue
            if not name or not raw or key in ended:raise ValueError(f"Row {line}: incomplete or noncontiguous {key}")
            if key=="misc_bool":
                if raw not in ("0","1"):raise ValueError(f"Row {line}: BOOL requires 0 or 1")
                value=bool(int(raw))
                if "communication bypass" in name.casefold() and value:
                    raise ValueError("Communication bypass must not be enabled by the setup importer")
            elif key in ("misc_int","misc_dint"):
                if not re.fullmatch(r"[+-]?\d+",raw):raise ValueError(f"Row {line}: invalid integer")
                value=int(raw);bits=16 if key=="misc_int" else 32
                if not -(1<<(bits-1))<=value<(1<<(bits-1)):raise ValueError(f"Row {line}: integer out of range")
            else:
                try:value=float(raw)
                except ValueError as exc:raise ValueError(f"Row {line}: invalid REAL") from exc
                if not math.isfinite(value):raise ValueError(f"Row {line}: non-finite REAL")
            if len(result[key])>=960:raise ValueError("Miscellaneous array exceeds 960 entries")
            result[key].append({"index":len(result[key]),"name":name,"value":value})
    if any(not result[k] for k in KEYS[:3]):raise ValueError("BOOL, INT and REAL arrays are required")
    return result

def read(path):
    p=Path(path)
    if not p.is_absolute() or p.suffix.lower()!=".xls":raise ValueError("Select an absolute path to the miscellaneous XLS")
    with p.open("rb") as stream:return parse(stream.read(LIMIT+1))

def mapped_values(data,mapping):
    fields=[r for r in mapping["rows"] if r["sheet"]=="SystemSetup"]
    if not fields:raise ValueError("No configured SystemSetup tags")
    result=AvailableValues();bindings=[];covered=set()
    for field in fields:
        source=field["source"] or field["name"]
        match=re.fullmatch(r"(misc_bool|misc_int|misc_real|misc_dint)(?:\[(0|[1-9]\d*)\])?",source)
        if not match:raise ValueError("Unmapped SystemSetup source: "+source)
        key=match[1];rows=data[key]
        scalar=match[2] is not None
        count=field["count"]
        indexes=[int(match[2])] if scalar else list(range(count))
        if not indexes or (scalar and (max(indexes)>=len(rows) or count!=1)) or (not scalar and len(rows)>count):
            raise ValueError(f"{source}: source contains {len(rows)} entries; configured count {field['count']} does not match")
        if any((key,i) in covered for i in indexes):raise ValueError("Duplicate SystemSetup binding: "+source)
        covered.update((key,i) for i in indexes)
        kind=field["type"];values=[rows[i]["value"] if i<len(rows) else False if key=="misc_bool" else 0 for i in indexes]
        if not scalar and len(rows)<count:result.padded[source]=len(rows)
        if key=="misc_bool":
            if kind=="boolean":pass
            elif kind in ("int16","uint16","int32","uint32"):values=[int(v) for v in values]
            else:raise ValueError("Invalid BOOL storage type: "+source)
        elif key=="misc_real":
            if kind!="real32":raise ValueError("REAL requires real32: "+source)
        elif kind not in ("int16","uint16","int32","uint32","int64","uint64"):
            raise ValueError("Integer storage type required: "+source)
        if source in result:raise ValueError("Duplicate SystemSetup source: "+source)
        result[source]=values[0] if len(values)==1 else values
        bindings.append({"source":source,"address":field["address"],"type":kind,"count":field["count"]})
    # BOOL/INT/REAL are required. DINT is included only if explicitly mapped,
    # but partial DINT coverage is rejected too.
    required=set(KEYS[:3])|{k for k,i in covered}
    missing={(k,i) for k in required for i in range(len(data[k]))}-covered
    if missing:raise ValueError("Missing SystemSetup bindings: "+", ".join(f"{k}[{i}]" for k,i in sorted(missing)[:12]))
    return result,bindings
