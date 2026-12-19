"""String-based profile editor backed by the existing settings recipe catalog."""
import csv
import hashlib
import io
import json
from copy import deepcopy

MAX_FILE=4*1024*1024
MAX_RECIPES=10000
MAX_PARAMETERS=10000

def revision(recipes):
    return hashlib.sha256(json.dumps(recipes,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def fields(mapping):
    return {row["source"] or row["name"]:{"type":row["type"],"count":row["count"]}
            for row in mapping["rows"] if row["sheet"]=="Recipe"}

def display(value):
    return json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(",",":"))

def slots(bindings):
    """Each PLC array element has a stable zero-based index. Strings are one control."""
    return [(source,i) for source,b in bindings.items()
            for i in range(1 if b.get("type")=="string" else b.get("count",1))]

def slot_key(source,index):
    return json.dumps([source,index],ensure_ascii=False,separators=(",",":"))

def editor_rows(value,bindings,labels=None):
    labels=labels or {}
    if not isinstance(value,dict):
        if len(bindings)!=1:return None
        value={next(iter(bindings)):value}
    out=[]
    for source,v in value.items():
        # Legacy data may not match the active map. Show its individual values
        # but require a deliberate mapping correction before edited data is saved.
        parts=v if isinstance(v,list) else [v]
        for index,item in enumerate(parts):
            name=labels.get(slot_key(source,index),f"{source} {index+1}" if len(parts)>1 else source)
            out.append({"name":name,"value":item if isinstance(item,str) else display(item),"source":source,"index":index})
    return out

def parse_scalar(raw,kind,key):
    if not isinstance(raw,str) or len(raw)>65536 or "\x00" in raw:
        raise ValueError("Invalid value: "+key)
    if kind=="string":return raw
    if not raw.strip():raise ValueError("Enter a value for "+key)
    try:
        if kind=="boolean":
            if raw.strip().lower() in ("true","1"):return True
            if raw.strip().lower() in ("false","0"):return False
            raise ValueError("Use true or false")
        if kind and kind.startswith(("int","uint")):
            value=int(raw,10)
            bits=int(kind.lstrip("uint"))
            signed=kind.startswith("int")
            if not (-(1<<(bits-1)) if signed else 0)<=value<=((1<<(bits-1))-1 if signed else (1<<bits)-1):
                raise ValueError("Integer out of range")
        elif kind=="real32":
            import math,struct
            value=float(raw)
            if not math.isfinite(value):raise ValueError("Non-finite number")
            struct.pack("<f",value)
        else:
            raise ValueError("Unsupported PLC type")
        return value
    except (ValueError,OverflowError) as exc:
        raise ValueError("Invalid "+str(kind)+" value for "+key) from exc

def compile_controls(rows,bindings):
    expected=set(slots(bindings));values={};labels={};names=set()
    if not isinstance(rows,list) or not 1<=len(rows)<=MAX_PARAMETERS:
        raise ValueError("Enter at least one parameter")
    for row in rows:
        if not isinstance(row,dict) or set(row)!={"name","value","source","index"}:
            raise ValueError("Invalid parameter control")
        name=valid_name(row["name"])
        if name.casefold() in names:raise ValueError("Duplicate parameter name: "+name)
        names.add(name.casefold())
        source,index=row["source"],row["index"]
        if not isinstance(source,str) or type(index) is not int or (source,index) not in expected:
            raise ValueError("Select a valid PLC array element for "+name)
        if (source,index) in values:raise ValueError("Duplicate PLC array index: "+source+"["+str(index)+"]")
        binding=bindings[source]
        value=parse_scalar(row["value"],binding["type"],name)
        if binding["type"]=="string":
            try:encoded=value.encode("ascii")
            except UnicodeError as exc:raise ValueError("Non-ASCII PLC string: "+name) from exc
            if len(encoded)>binding.get("count",1):raise ValueError("PLC string exceeds capacity: "+name)
        values[source,index]=value
        labels[slot_key(source,index)]=name
    if set(values)!=expected:
        missing=sorted(expected-set(values))
        raise ValueError("Missing PLC array elements: "+", ".join(f"{s}[{i}]" for s,i in missing[:12]))
    profile={}
    for source,b in bindings.items():
        count=1 if b["type"]=="string" else b.get("count",1)
        items=[values[source,i] for i in range(count)]
        profile[source]=items[0] if count==1 else items
    return profile,labels

def catalog(recipes,bindings):
    return {"revision":revision(recipes),"bindings":bindings,"profiles":[
        {"name":name,"parameters":editor_rows(r["profile"],bindings,r.get("profile_labels"))}
        for name,r in recipes.items()]}

def valid_name(name):
    if not isinstance(name,str) or not name.strip() or name!=name.strip() or len(name)>128 or any(ord(c)<32 for c in name):
        raise ValueError("Enter a valid profile or parameter name (1–128 characters)")
    return name

def parse_rows(rows,bindings):
    if not isinstance(rows,list) or not rows or len(rows)>MAX_PARAMETERS:
        raise ValueError("Enter at least one parameter")
    result={}
    for row in rows:
        if not isinstance(row,dict) or set(row)!={"name","value"}:raise ValueError("Invalid parameter row")
        key=valid_name(row["name"]);raw=row["value"]
        if key in result:raise ValueError("Duplicate parameter: "+key)
        if not isinstance(raw,str) or len(raw)>65536 or "\x00" in raw:raise ValueError("Invalid value: "+key)
        kind=bindings.get(key,{}).get("type")
        try:
            value=json.loads(raw,parse_constant=lambda x: (_ for _ in ()).throw(ValueError("Non-finite number")))
        except (ValueError,TypeError):
            if kind and kind!="string":raise ValueError("Enter a JSON number, Boolean or array for "+key)
            value=raw
        if kind=="string":
            # Quoted JSON strings round-trip; unquoted text (including leading zeros) is literal.
            if not isinstance(value,str):value=raw
        if not isinstance(value,(str,int,float,bool,list)) or isinstance(value,list) and any(not isinstance(item,(str,int,float,bool)) for item in value):
            raise ValueError("Unsupported parameter value: "+key)
        try:json.dumps(value,allow_nan=False)
        except ValueError as exc:raise ValueError("Non-finite value: "+key) from exc
        result[key]=value
    return result

def merge(recipes,profiles,bindings,mapping,external):
    if not isinstance(profiles,list) or not 1<=len(profiles)<=MAX_RECIPES:raise ValueError("Keep at least one profile")
    result={}
    folded=set()
    for item in profiles:
        if not isinstance(item,dict) or set(item)!={"name","parameters"}:raise ValueError("Invalid profile")
        name=valid_name(item["name"])
        if name.casefold() in folded:raise ValueError("Duplicate profile: "+name)
        folded.add(name.casefold())
        old=recipes.get(name)
        rows=item["parameters"]
        if rows is None:
            if old is None or editor_rows(old["profile"],bindings,old.get("profile_labels")) is not None:raise ValueError("Profile requires parameters")
            result[name]=deepcopy(old);continue
        if old is not None and rows==editor_rows(old["profile"],bindings,old.get("profile_labels")):
            result[name]=deepcopy(old);continue
        if external.get(name,{}).get("profile"):
            raise ValueError("Remove legacy external Profile source before editing "+name)
        if not isinstance(rows,list):raise ValueError("Invalid parameter rows")
        if rows and any(isinstance(row,dict) and ("source" in row or "index" in row) for row in rows):
            profile,labels=compile_controls(rows,bindings)
        else:
            # Backward compatibility with legacy CSV/JSON imports and callers.
            profile=parse_rows(rows,bindings)
            labels={}
        # Never copy another recipe's calibration/setup or invent PLC values.
        result[name]={**(deepcopy(old) if old else {"setup":{},"calibration":{}}),"profile":profile}
        if labels:result[name]["profile_labels"]=labels
        else:result[name].pop("profile_labels",None)
    missing=set(mapping.values())-set(result)
    if missing:raise ValueError("Remove barcode mappings first: "+", ".join(sorted(missing)))
    removed=set(external)-set(result)
    if any(any(external[name].values()) for name in removed):
        raise ValueError("Remove external source configuration before deleting its profile")
    if len(json.dumps(result,ensure_ascii=False).encode())>MAX_FILE:raise ValueError("Profile catalog exceeds 4 MB")
    return result

def export_csv(profiles):
    stream=io.StringIO(newline="")
    writer=csv.writer(stream)
    extended=any("source" in row for p in profiles for row in (p["parameters"] or []))
    writer.writerow(["profile","parameter","value","source","index"] if extended else ["profile","parameter","value"])
    for profile in profiles:
        if profile["parameters"] is None:raise ValueError("Map legacy unnamed values before exporting CSV")
        for row in profile["parameters"]:
            # Prefix all cells with a literal apostrophe to prevent spreadsheet formula execution.
            cells=["'"+profile["name"],"'"+row["name"],"'"+row["value"]]
            if extended:cells.extend(["'"+row["source"],str(row["index"])] if "source" in row else ["",""])
            writer.writerow(cells)
    return stream.getvalue()

def import_csv(text):
    reader=csv.DictReader(io.StringIO(text,newline=""))
    if reader.fieldnames not in (["profile","parameter","value"],["profile","parameter","value","source","index"]):
        raise ValueError("CSV columns must be profile,parameter,value with optional source,index")
    result={}
    def unquote(s):return s[1:] if s.startswith("'") else s
    for row in reader:
        if None in row or any(v is None for v in row.values()):raise ValueError("Invalid CSV row")
        name,key,value=(unquote(row[k]) for k in ("profile","parameter","value"))
        item={"name":key,"value":value}
        if row.get("source") or row.get("index"):
            item.update(source=unquote(row["source"]),index=int(row["index"]))
        result.setdefault(name,[]).append(item)
    return [{"name":k,"parameters":v} for k,v in result.items()]
