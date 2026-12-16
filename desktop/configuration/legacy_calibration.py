"""Read LabVIEW tab-delimited calibration exports with an XLS extension.
Column positions are intentional: the source repeats the SENSITIVITY heading.
Never infer PLC addresses. Use the configured coefficient mapping.
"""
import csv
import math
import re
from io import StringIO
from pathlib import Path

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

def mapped_values(rows,mapping):
    """Explicit Source bindings: full arrays or A<n>.<field> scalars.
    The configured tag map determines integer/Boolean storage of flags.
    If neither linear field has a PLC binding, the polynomial B/C destinations
    receive XLS M/offset, while A retains its XLS polynomial value.
    No implicit padding, truncation, coefficient recomputation or default values.
    """
    fields=[r for r in mapping["rows"] if r["sheet"]=="Calibration"]
    if not fields:raise ValueError("No configured Calibration PLC tags")
    linear_keys={"linear_m","linear_offset"}
    configured_keys={(field["source"] or field["name"]).rsplit(".",1)[-1] for field in fields}
    shared_coefficients=not (configured_keys & linear_keys)
    effective_fields={"polynomial_b":"linear_m","polynomial_c":"linear_offset"} if shared_coefficients else {}
    result={};bindings=[];covered=set()
    for field in fields:
        source=field["source"] or field["name"]
        scalar=re.fullmatch(r"A(0|[1-9][0-9]*)\.([a-z_]+)",source)
        if scalar:
            idx=int(scalar[1]);key=scalar[2]
            if idx>=len(rows) or key not in COLUMNS or field["count"]!=1:
                raise ValueError("Invalid scalar calibration source "+source)
            values=[rows[idx][effective_fields.get(key,key)]]
            channels=[idx]
        else:
            key=source
            if key not in COLUMNS:raise ValueError("Unmapped calibration source "+source+"; use explicit XLS field names")
            values=[r[effective_fields.get(key,key)] for r in rows]
            channels=list(range(len(rows)))
            if field["count"]!=len(values):raise ValueError(f"{source}: file has {len(values)} channels, PLC tag count is {field['count']}")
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
        bindings.append({"source":source,"xls_source":xls_source,"values":values,"tag":field["name"],"address":field["address"],"type":kind,"count":field["count"]})
    required=set(COLUMNS)-linear_keys if shared_coefficients else set(COLUMNS)
    missing={(i,k) for i in range(len(rows)) for k in required}-covered
    if missing:
        raise ValueError("Missing calibration bindings: "+", ".join(f"A{i}.{k}" for i,k in sorted(missing)[:12]))
    return result,bindings
