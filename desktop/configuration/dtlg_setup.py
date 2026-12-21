"""Strict reader for the single-record LabVIEW System Setup DTLG schema.
Schema qualified against the supplied data file, not arbitrary LabVIEW datalogs.
Unknown schemas are rejected, never interpreted using guessed offsets.
"""
import hashlib
import math
import re
import struct
from pathlib import Path

LIMIT=4*1024*1024
SCHEMA_HASH="925e1498cda310027bba719fa052f75840239c72b106590d18d09fb9c591136a"
FORMATS={0x21:"B",0x0a:"d",0x09:"f",0x07:"I",0x05:"B",0x06:"H"}
SOURCE_KEYS={"setup":("misc_bool","misc_real","misc_int"),"trip_limits":("fault_min","fault_max","fault_delay")}

def decode(data):
    if not isinstance(data,bytes) or not 20<=len(data)<=LIMIT:raise ValueError("Invalid DTLG size")
    magic,version,flags,records,index,count=struct.unpack_from(">4sHHIII",data)
    if (magic,version,flags,records,index,count)!=(b"DTLG",2048,32773,1,898,37):
        raise ValueError("Unsupported DTLG header or record count")
    if len(data)<902 or hashlib.sha256(data[20:894]).hexdigest()!=SCHEMA_HASH:
        raise ValueError("Unsupported LabVIEW cluster schema")
    root,ref,offset=struct.unpack_from(">HHI",data,894)
    if (root,ref)!=(1,36) or offset<902 or offset>=len(data):
        raise ValueError("Invalid DTLG record pointer")
    if any(data[902:offset]):raise ValueError("Unsupported record padding")
    # Fingerprint above validates exact descriptor structure before parsing it.
    types=[];p=20
    for _ in range(count):
        n,raw_type=struct.unpack_from(">HH",data,p)
        x=data[p+4:p+n];t=raw_type&255
        if t==0x50:
            k=struct.unpack_from(">H",x)[0];refs=list(struct.unpack_from(">"+str(k)+"H",x,2));j=2+2*k
        elif t==0x40:
            k=struct.unpack_from(">H",x)[0];j=2+4*k;refs=[struct.unpack_from(">H",x,j)[0]];j+=2
        else:k=0;refs=[];j=4 if t==0x30 else 0
        name=x[j+1:j+1+x[j]].decode("ascii")
        types.append((t,k,refs,name));p+=n
    p=offset;budget=100000
    def take(n):
        nonlocal p
        if n<0 or n>len(data)-p:raise ValueError("Truncated DTLG record")
        value=data[p:p+n];p+=n;return value
    def num(fmt):
        return struct.unpack(">"+fmt,take(struct.calcsize(">"+fmt)))[0]
    def value(i):
        nonlocal budget
        budget-=1
        if budget<0:raise ValueError("DTLG record exceeds element budget")
        t,k,refs,_=types[i]
        if t==0x50:return {types[r][3]:value(r) for r in refs}
        if t==0x40:
            dims=[num("I") for _ in range(k)]
            length=math.prod(dims)
            if length>budget or any(d>100000 for d in dims):raise ValueError("Invalid DTLG array dimensions")
            vals=[value(refs[0]) for _ in range(length)]
            return vals if k==1 else {"shape":dims,"values":vals}
        if t==0x30:
            n=num("I")
            if n>10000:raise ValueError("DTLG string too long")
            return take(n).decode("latin1")
        v=num(FORMATS[t])
        if t==0x21 and v not in (0,1):raise ValueError("Invalid DTLG Boolean")
        if isinstance(v,float) and not math.isfinite(v):raise ValueError("Non-finite DTLG number")
        return v
    result=value(36)
    if p!=len(data):raise ValueError("Unexpected trailing DTLG data")
    return result

def selected(data):
    clusters=decode(data)
    fault=clusters["Fault Limits"]
    def named(cluster,field):
        names=cluster["PARAMETER NAMES"]
        return [{"index":i,"name":names[i] if i<len(names) else "","value":v}
                for i,v in enumerate(cluster[field])]
    arrays={"misc_bool":named(clusters["System Setup-Bool"],"DATA"),
            "misc_real":named(clusters["System Setup-Real"],"DATA"),
            "misc_int":named(clusters["System Setup-Int"],"DATA"),
            "fault_min":named(fault,"MIN"),"fault_max":named(fault,"MAX"),
            "fault_delay":named(fault," DELAY")}
    for item in arrays["misc_bool"]:item["value"]=bool(item["value"])
    return arrays

def read(path):
    p=Path(path)
    if not p.is_absolute():raise ValueError("Select an absolute DTLG path")
    with p.open("rb") as stream:return selected(stream.read(LIMIT+1))

def issues(arrays):
    errors=[]
    if any(not arrays[k] for keys in SOURCE_KEYS.values() for k in keys):
        errors.append("One or more required arrays are empty")
    for lo,hi in zip(arrays["fault_min"],arrays["fault_max"]):
        if lo["value"]>hi["value"]:
            errors.append(f"Fault index {lo['index']}: MIN {lo['value']:g} exceeds MAX {hi['value']:g}")
    for item in arrays["fault_delay"]:
        if item["value"]<0:errors.append(f"Fault delay index {item['index']} is negative")
    for item in arrays["misc_bool"]:
        if item["value"] and (item["index"]==0 or "communication bypass" in item["name"].casefold()):
            errors.append("Communication bypass must remain disabled")
    return errors

class AvailableValues(dict):
    """Validated named bindings with explicit unavailable-file destinations."""
    def __init__(self):
        super().__init__()
        self.skipped={}
        self.padded={}  # source -> number of original file values

def _name(value):
    return " ".join(value.casefold().split())

TRIP_SUFFIXES={
    "min":"fault_min","minimum":"fault_min","low limit":"fault_min","low limit (real)":"fault_min","fault min":"fault_min",
    "max":"fault_max","maximum":"fault_max","high limit":"fault_max","high limit (real)":"fault_max","fault max":"fault_max",
    "delay":"fault_delay","set delay":"fault_delay","set delay (sec)":"fault_delay",
    "fault delay":"fault_delay","fault delay (sec)":"fault_delay","delay (sec)":"fault_delay",
}

def _source_rows(source,field,arrays,group):
    expected=SOURCE_KEYS[group]
    if source in expected:return source,arrays[source]
    match=re.fullmatch(r"(misc_bool|misc_real|misc_int|fault_min|fault_max|fault_delay)\[(0|[1-9]\d*)\]",source)
    if match and match[1] in expected:
        key=match[1];idx=int(match[2])
        return key, [arrays[key][idx]] if idx<len(arrays[key]) else []
    if group=="trip_limits":
        name=re.fullmatch(r"(.+)\s*[-–—]\s*(.+)",source)
        if not name:return None,[]
        key=TRIP_SUFFIXES.get(_name(name[2]))
        if key is None:return None,[]
        matches=[(key,r) for r in arrays[key] if r["name"] and _name(r["name"])==_name(name[1])]
    else:
        matches=[(key,r) for key in expected for r in arrays[key] if r["name"] and _name(r["name"])==_name(source)]
    if len(matches)>1:raise ValueError("Ambiguous DTLG source: "+source)
    if not matches:return None,[]
    key,row=matches[0]
    return key,[row]

def mapped_values(arrays,mapping,groups=("setup","trip_limits")):
    """Resolve configured source arrays or exact named scalar values.
    Explicit arrays are zero-filled to their configured count; absent named scalars are skipped.
    """
    errors=[]
    if "setup" in groups:
        for item in arrays["misc_bool"]:
            if item["value"] and (item["index"]==0 or "communication bypass" in item["name"].casefold()):
                errors.append("Communication bypass must remain disabled")
    if "trip_limits" in groups:
        for lo,hi in zip(arrays["fault_min"],arrays["fault_max"]):
            if lo["value"]>hi["value"]:errors.append(f"Fault index {lo['index']}: MIN {lo['value']:g} exceeds MAX {hi['value']:g}")
        for item in arrays["fault_delay"]:
            if item["value"]<0:errors.append(f"Fault delay index {item['index']} is negative")
    if errors:raise ValueError("; ".join(errors))
    result={}
    for group in groups:
        sheet={"setup":"SystemSetup","trip_limits":"TripLimits"}[group]
        fields=[f for f in mapping["rows"] if f["sheet"]==sheet]
        if not fields:raise ValueError("No configured "+sheet+" tags")
        mapped=AvailableValues();covered=set()
        for field in fields:
            source=field["source"] or field["name"]
            if source in mapped or source in mapped.skipped:raise ValueError("Duplicate "+sheet+" source: "+source)
            key,rows=_source_rows(source,field,arrays,group)
            array=source in SOURCE_KEYS[group]
            if not rows and not array:
                mapped.skipped[source]="No matching value in DTLG file"
                continue
            vals=[r["value"] for r in rows]
            count=field["count"]
            if len(vals)>count or (not array and count!=len(vals)):
                raise ValueError(f"{source}: file length {len(vals)} differs from PLC count {count}")
            points={(key,i) for i in range(count)} if array else {(key,r["index"]) for r in rows}
            if len(vals)<count:
                mapped.padded[source]=len(vals)
                vals.extend([False if key=="misc_bool" else 0]*(count-len(vals)))
            if points & covered:raise ValueError("Duplicate "+sheet+" source binding: "+source)
            covered.update(points)
            kind=field["type"]
            if key=="misc_bool":
                if kind=="boolean":pass
                elif kind in ("int16","uint16","int32","uint32"):vals=[int(v) for v in vals]
                else:raise ValueError("Invalid BOOL mapping: "+source)
            elif key=="misc_int":
                if kind not in ("int16","uint16","int32","uint32","int64","uint64"):
                    raise ValueError("Integer PLC mapping required: "+source)
                if any(not float(v).is_integer() for v in vals):raise ValueError("MISC INT contains nonintegral values")
                vals=[int(v) for v in vals]
            elif kind!="real32":raise ValueError("REAL32 PLC mapping required: "+source)
            mapped[source]=vals[0] if len(vals)==1 else vals
        result[group]=mapped
    return result
