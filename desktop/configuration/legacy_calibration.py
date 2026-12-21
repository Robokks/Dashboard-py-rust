"""Read LabVIEW tab-delimited calibration exports with an XLS extension.
Column positions are intentional: the source repeats the SENSITIVITY heading.
Never infer PLC addresses. Use the configured coefficient mapping.
"""
import csv
import math
import re
from io import StringIO
from pathlib import Path
from .dtlg_setup import AvailableValues

HEADER=("INDEX","PARAMETER NAME","MEASUREMENT UNIT","SENSITIVITY","SENSITIVITY","SENSITIVITY",
        "SENSOR SERIAL NO.","OUTPUT UNIT","RATED OUTPUT","MEASUREMENT UNIT","MEASUREMENT FULL SCALE",
        "SENSITIVITY","OFFSET","# SAMPLES","INVERT","ABSOLUTE","CALIBRATION INTERVAL","CALIBRATED DATE","CALIBRATED DUE DATE")
# Exactly seven user-approved write fields. Remaining columns are metadata.
COLUMNS={"polynomial_a":3,"polynomial_b":4,"polynomial_c":5,
         "linear_m":11,"linear_offset":12,"invert":14,"absolute":15}
FLAGS={"invert","absolute"}

def parse(data):
    if len(data)>4*1024*1024:raise ValueError("Calibration file exceeds 4 MB")
    try:
        text=data.decode("utf-16") if data.startswith((b"\xff\xfe",b"\xfe\xff")) else data.decode("utf-8-sig")
    except UnicodeError as exc:raise ValueError("Expected LabVIEW tab-separated XLS text, not a binary Excel workbook") from exc
    reader=csv.reader(StringIO(text,newline=""),delimiter="\t",strict=True)
    header=next(reader,[])
    if tuple(c.strip().upper() for c in header)!=HEADER:
        raise ValueError("Calibration XLS requires the original 19-column LabVIEW header")
    rows={}
    for line,cells in enumerate(reader,2):
        if not any(c.strip() for c in cells):continue
        if len(cells)!=19:raise ValueError(f"Row {line}: expected 19 columns")
        cells=[c.strip() for c in cells]
        match=re.fullmatch(r"A(0|[1-9][0-9]{0,2})",cells[0],re.IGNORECASE)
        if not match:raise ValueError(f"Row {line}: expected channel index A0, A1, ...")
        idx=int(match[1])
        if idx in rows:raise ValueError("Duplicate calibration channel A"+str(idx))
        if not cells[1]:raise ValueError(f"Row {line}: parameter name is empty")
        values={}
        for key,col in COLUMNS.items():
            try:value=float(cells[col])
            except ValueError as exc:raise ValueError(f"A{idx}: invalid {key}") from exc
            if not math.isfinite(value):raise ValueError(f"A{idx}: non-finite {key}")
            if key in FLAGS:
                if value not in (0,1):raise ValueError(f"A{idx}: {key} must be 0 or 1")
                value=int(value)
            values[key]=value
        rows[idx]={"index":"A"+str(idx),"parameter":cells[1],"unit":cells[2],
                   "sensor_serial":cells[6],"output_unit":cells[7],"full_scale_unit":cells[9],
                   "rated_output":cells[8],"full_scale":cells[10],"samples":cells[13],
                   "interval":cells[16],"calibrated_date":cells[17],"due_date":cells[18],**values}
    if not rows or sorted(rows)!=list(range(len(rows))):raise ValueError("Calibration indices must be contiguous from A0; no missing channels")
    return [rows[i] for i in range(len(rows))]

def read(path):
    p=Path(path)
    if not p.is_absolute() or p.suffix.lower()!=".xls":raise ValueError("Select an absolute path to a LabVIEW calibration XLS")
    with p.open("rb") as stream:return parse(stream.read(4*1024*1024+1))

# Match named scalar tags to exact workbook parameter names, never to an address
# or row position guessed from the configured PLC address.
NAMED_SUFFIXES={
    "a":"polynomial_a","b":"polynomial_b","c":"polynomial_c",
    "m":"linear_m","offset":"linear_offset",
    "signed bit":"invert","invert":"invert","abs bit":"absolute","absolute":"absolute",
}

def _parameter_key(name):
    return " ".join(name.casefold().replace("_"," ").split())

def _resolve_source(rows,field):
    source=field["source"] or field["name"]
    scalar=re.fullmatch(r"A(0|[1-9][0-9]*)\.([a-z_]+)",source)
    if scalar:
        idx,key=int(scalar[1]),scalar[2]
        if idx>=len(rows) or key not in COLUMNS or field["count"]!=1:
            raise ValueError("Invalid scalar calibration source "+source)
        return idx,key
    if source in COLUMNS:return None,source
    named=re.fullmatch(r"(.+)\s*[-–—]\s*(.+)",source)
    if named:
        key=NAMED_SUFFIXES.get(_parameter_key(named[2]))
        if key is not None:
            matches=[i for i,r in enumerate(rows) if _parameter_key(r["parameter"])==_parameter_key(named[1])]
            if len(matches)!=1:
                raise ValueError("Calibration parameter must match exactly one XLS row: "+named[1])
            if field["count"]!=1:raise ValueError(source+": named calibration tag count must be 1")
            return matches[0],key
    raise ValueError("Unmapped calibration source "+source+"; use explicit XLS field names or Parameter Name - coefficient")

def mapped_values(rows,mapping):
    """Resolve explicit arrays/scalars or exact workbook-parameter tag names.

    A/B/C/Offset maps without a dedicated M register use XLS A, M, C,
    offset respectively. Legacy A/B/C-only maps retain the previously
    qualified A, M, offset rule. Full A/B/C/M/Offset maps remain explicit.
    """
    fields=[r for r in mapping["rows"] if r["sheet"]=="Calibration"]
    if not fields:raise ValueError("No configured Calibration PLC tags")
    resolved=[(field,*_resolve_source(rows,field)) for field in fields]
    linear_keys={"linear_m","linear_offset"}
    configured_keys={key for _,_,key in resolved}
    if "linear_m" in configured_keys:
        # Dedicated M register: require all seven original fields per channel.
        required=set(COLUMNS)
        effective_fields={}
    elif "linear_offset" in configured_keys:
        # SML A/B/C/Offset layout: B is M, C remains the XLS polynomial C.
        required=set(COLUMNS)-{"linear_m"}
        effective_fields={"polynomial_b":"linear_m"}
    else:
        # Backward compatibility with a three-coefficient map (no Offset).
        required=set(COLUMNS)-linear_keys
        effective_fields={"polynomial_b":"linear_m","polynomial_c":"linear_offset"}
    result=AvailableValues();bindings=[];covered=set()
    for field,idx,key in resolved:
        source=field["source"] or field["name"]
        scalar=idx is not None
        count=field["count"]
        channels=[idx] if scalar else list(range(count))
        if not scalar and len(rows)>count:
            raise ValueError(f"{source}: file has {len(rows)} channels, PLC tag count is {count}")
        values=[rows[i][effective_fields.get(key,key)] if i<len(rows) else 0 for i in channels]
        if not scalar and len(rows)<count:result.padded[source]=len(rows)
        for channel in channels:
            pair=(channel,key)
            if pair in covered:raise ValueError(f"Duplicate write binding A{channel}.{key}")
            covered.add(pair)
        kind=field["type"]
        if key in FLAGS:
            if kind=="boolean":values=[bool(v) for v in values]
            elif kind=="real32":values=[float(v) for v in values]
            elif not kind.startswith(("int","uint")):raise ValueError("Invalid flag tag type for "+source)
        elif kind!="real32":
            raise ValueError(source+" requires REAL32 to preserve fractional calibration values")
        value=values[0] if field["count"]==1 else values
        if source in result and result[source]!=value:raise ValueError("Conflicting source binding "+source)
        result[source]=value
        xls_key=effective_fields.get(key,key)
        xls_source=f"A{idx}.{xls_key}" if scalar else xls_key
        bindings.append({"source":source,"xls_source":xls_source,"values":values,"tag":field["name"],"address":field["address"],"type":kind,"count":field["count"],"initialized_count":field["count"]-result.padded.get(source,field["count"])})
    # Scalar tags select the channels present in the active PLC tag map.
    # Unmapped XLS channels (e.g. unused AI spares) have no write destination.
    # Array bindings still cover every XLS channel and retain exact-count checks.
    # Never accept an incomplete set of coefficients for a configured channel.
    configured_channels={i for i,_ in covered}
    missing={(i,k) for i in configured_channels for k in required}-covered
    if missing:
        raise ValueError("Missing calibration bindings: "+", ".join(f"A{i}.{k}" for i,k in sorted(missing)[:12]))
    return result,bindings
