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

def editor_rows(value,bindings):
    if isinstance(value,dict):return [{"name":k,"value":display(v)} for k,v in value.items()]
    if len(bindings)==1:return [{"name":next(iter(bindings)),"value":display(value)}]
    return None

def catalog(recipes,bindings):
    return {"revision":revision(recipes),"bindings":bindings,"profiles":[
        {"name":name,"parameters":editor_rows(r["profile"],bindings)}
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
            if old is None:raise ValueError("New profile requires parameters")
            result[name]=deepcopy(old);continue
        if old is not None and rows==editor_rows(old["profile"],bindings):
            result[name]=deepcopy(old);continue
        if external.get(name,{}).get("profile"):
            raise ValueError("Remove legacy external Profile source before editing "+name)
        profile=parse_rows(rows,bindings)
        # Never copy another recipe's calibration/setup or invent PLC values.
        result[name]={**(deepcopy(old) if old else {"setup":{},"calibration":{}}),"profile":profile}
    missing=set(mapping.values())-set(result)
    if missing:raise ValueError("Remove barcode mappings first: "+", ".join(sorted(missing)))
    removed=set(external)-set(result)
    if any(any(external[name].values()) for name in removed):
        raise ValueError("Remove external source configuration before deleting its profile")
    if len(json.dumps(result,ensure_ascii=False).encode())>MAX_FILE:raise ValueError("Profile catalog exceeds 4 MB")
    return result

def export_csv(profiles):
    stream=io.StringIO(newline="")
    writer=csv.writer(stream);writer.writerow(["profile","parameter","value"])
    for profile in profiles:
        if profile["parameters"] is None:raise ValueError("Map legacy unnamed values before exporting CSV")
        for row in profile["parameters"]:
            # Prefix all cells with a literal apostrophe to prevent spreadsheet formula execution.
            writer.writerow(["'"+profile["name"],"'"+row["name"],"'"+row["value"]])
    return stream.getvalue()

def import_csv(text):
    reader=csv.DictReader(io.StringIO(text,newline=""))
    if reader.fieldnames!=["profile","parameter","value"]:raise ValueError("CSV columns must be profile,parameter,value")
    result={}
    def unquote(s):return s[1:] if s.startswith("'") else s
    for row in reader:
        if None in row or any(v is None for v in row.values()):raise ValueError("Invalid CSV row")
        name,key,value=(unquote(row[k]) for k in reader.fieldnames)
        result.setdefault(name,[]).append({"name":key,"value":value})
    return [{"name":k,"parameters":v} for k,v in result.items()]
