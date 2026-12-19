"""Project model catalog and deterministic serial-number matching."""
import json
import hashlib
from pathlib import Path
from desktop.plc.plc_transactions import split_address

MODEL_BINDING="model_no"
PROGRAM_BINDING="drive_program_no"
PROGRAM_ALIAS="prg_no"
MODEL_EVENTS=(MODEL_BINDING,PROGRAM_BINDING)
DEFAULT={"models":[],"write_to_plc":False,"selected":None}

def label(value,what):
    if not isinstance(value,str) or not value.strip() or len(value.strip())>100 or any(ord(c)<32 or ord(c)==127 for c in value):
        raise ValueError("Enter a valid "+what)
    return value.strip()

def real_number(value,what):
    # Drive/model indices are integral REAL32 values with lossless representation.
    if type(value) is not int or not 0<=value<=65535:raise ValueError(what+" must be an integer from 0 to 65535")
    return value

def normalize_models(models):
    if not isinstance(models,list) or len(models)>500:raise ValueError("Invalid model list (maximum 500)")
    result=[];names=set();patterns=set()
    for row in models:
        if not isinstance(row,dict) or set(row)!={"name","model_no","pattern","match_mode","programs","preferred"}:raise ValueError("Model, number, serial pattern and drive programs required")
        name=label(row["name"],"model name")
        if name.casefold() in names:raise ValueError("Duplicate model: "+name)
        names.add(name.casefold())
        model_no=real_number(row["model_no"],"Model number")
        pattern=label(row["pattern"],"serial pattern")
        mode=row["match_mode"]
        if mode!="master":raise ValueError("Use the existing barcode master extraction")
        key=(mode,pattern.casefold())
        if key in patterns:raise ValueError("Duplicate serial pattern")
        patterns.add(key)
        programs=row["programs"]
        if not isinstance(programs,list) or not 1<=len(programs)<=100:raise ValueError("Enter drive program options for "+name)
        options=[];labels=set()
        for p in programs:
            if not isinstance(p,dict) or set(p)!={"label","value"}:raise ValueError("Drive program label and REAL value required")
            title=label(p["label"],"drive program label")
            if title.casefold() in labels:raise ValueError("Duplicate drive program label in "+name)
            labels.add(title.casefold())
            options.append({"label":title,"value":real_number(p["value"],"Drive program value")})
        preferred=row["preferred"]
        if preferred is None and len(options)==1:preferred=options[0]["label"]
        if preferred is not None and preferred not in [p["label"] for p in options]:raise ValueError("Invalid preferred drive program for "+name)
        result.append({"name":name,"model_no":model_no,"pattern":pattern,"match_mode":mode,"programs":options,"preferred":preferred})
    return result

def selection(models,name,program):
    for item in models:
        if item["name"]==name:
            for p in item["programs"]:
                if p["label"]==program:return {"model":name,"model_no":item["model_no"],"program":program,"program_value":p["value"]}
    raise ValueError("Select a configured model and drive program")

class BarcodeRejected(ValueError):
    """A valid scanned serial has no usable model/program selection."""


def master_key(serial,barcode=None):
    # Shared serial extraction for production and diagnostic preview.
    barcode=barcode or {}
    start=barcode.get("serial_start",0);length=barcode.get("serial_length",0)
    if length:
        if len(serial)<start+length:raise BarcodeRejected("Serial too short for barcode master extraction")
        return serial[start:start+length]
    return serial


def model_for_key(models,key):
    matches=[item for item in models if item["pattern"].casefold()==key.casefold()]
    if len(matches)!=1:raise BarcodeRejected("No model matches barcode master key "+key if not matches else "Barcode master key matches multiple models")
    return matches[0]


def match_serial(value,serial,barcode=None):
    if not value["write_to_plc"]:return None
    model=model_for_key(value["models"],master_key(serial,barcode))
    if model["preferred"] is None:raise BarcodeRejected("Select a drive program for model "+model["name"]+" before scanning")
    return selection([model],model["name"],model["preferred"])

def plc_values(selected,mapping):
    require_bindings(mapping)
    return {MODEL_BINDING:selected["model_no"],PROGRAM_BINDING:selected["program_value"]}

def normalize(value):
    if not isinstance(value,dict) or set(value)!=set(DEFAULT) or type(value["write_to_plc"]) is not bool:raise ValueError("Invalid model catalog")
    models=normalize_models(value["models"])
    selected=value["selected"]
    if selected is not None:
        if not isinstance(selected,dict) or set(selected)!={"model","model_no","program","program_value"}:raise ValueError("Invalid saved model selection")
        selected=selection(models,selected["model"],selected["program"])
    return {"models":models,"write_to_plc":value["write_to_plc"],"selected":selected}

def revision(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode("utf8")).hexdigest()

class ModelCatalog:
    def __init__(self,root):self.path=Path(root)/"model-catalog.json"
    def read(self):return normalize(json.loads(self.path.read_text(encoding="utf8")) if self.path.exists() else DEFAULT)
    def save(self,value):
        value=normalize(value)
        temp=self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding="utf8")
        temp.replace(self.path)
        return value
    def edit(self,previous,models,write_to_plc):
        current=self.read()
        if previous!=revision(current):raise ValueError("Model catalog changed; reload before saving")
        models=normalize_models(models)
        selected=current["selected"]
        if selected:
            try:selected=selection(models,selected["model"],selected["program"])
            except ValueError:selected=None
        return self.save({"models":models,"write_to_plc":write_to_plc,"selected":selected})
    def select(self,current,selected):
        values=[{**m,"preferred":selected["program"]} if m["name"]==selected["model"] else m for m in current["models"]]
        return self.save({**current,"models":values,"selected":selected})

def binding_row(mapping,source):
    aliases=(PROGRAM_BINDING,PROGRAM_ALIAS) if source==PROGRAM_BINDING else (MODEL_BINDING,)
    rows=[r for r in mapping["rows"] if r["sheet"] in ("PCWrite","Recipe") and (r["source"] or r["name"]) in aliases]
    if len(rows)!=1:return None
    r=rows[0]
    try:device,start=split_address(r["address"])
    except ValueError:return None
    if device!="D" or r["count"]!=1 or r["type"]!="real32" or start+2>1<<24:return None
    return r

def binding(mapping,source):
    row=binding_row(mapping,source)
    if row is None:return None
    return {"address":row["address"],"type":row["type"],"source":row["source"] or row["name"],"sheet":row["sheet"]}

def bindings(mapping):
    result={source:binding(mapping,source) for source in MODEL_EVENTS}
    if all(result.values()):
        model_start=split_address(result[MODEL_BINDING]["address"])[1]
        program_start=split_address(result[PROGRAM_BINDING]["address"])[1]
        # Each REAL32 occupies two D words; even adjacent starting addresses overlap.
        if abs(model_start-program_start)<2:
            return dict.fromkeys(result)
    return result

def require_bindings(mapping):
    if not all(bindings(mapping).values()):raise ValueError("Map model_no and prg_no (or drive_program_no) to distinct D REAL32 tags with count 1 in Profile / recipe or PLC write before enabling automatic model download")


def recipe_owned_sources(mapping,events):
    """Recipe fields supplied by the barcode model selection, not a stale recipe."""
    if not any(source in events for source in MODEL_EVENTS):return set()
    require_bindings(mapping)
    return {row["source"] or row["name"] for source in MODEL_EVENTS if source in events
            for row in [binding_row(mapping,source)] if row["sheet"]=="Recipe"}

def legacy_profile_required(mapping,events):
    owned=recipe_owned_sources(mapping,events)
    fields={r["source"] or r["name"] for r in mapping["rows"] if r["sheet"]=="Recipe"}
    return not owned or bool(fields-owned)


def diagnostic_preview(value,serial,barcode,mapping,prepare_events,*,ack_required=True):
    """Pure verification only: encode expected operations, never execute them."""
    from ..plc.plc_transactions import expand_serial_events
    result={"serial":serial,"master_key":None,"enabled":value["write_to_plc"],
            "model":None,"model_no":None,"program":None,"program_value":None,
            "status":"waiting","message":"","fields":[],"mapping":bindings(mapping),
            "serial_start":barcode.get("serial_start",0),"serial_length":barcode.get("serial_length",0),
            "ack_required":ack_required}
    if not isinstance(serial,str) or not serial.strip() or len(serial)>100 or any(ord(x)<32 or ord(x)==127 for x in serial):
        result.update(status="invalid",message="Enter or scan a valid serial (1–100 characters)")
        return result
    serial=serial.strip();result["serial"]=serial
    selected=None
    try:
        key=master_key(serial,barcode);result["master_key"]=key
        model=model_for_key(value["models"],key)
        result.update(model=model["name"],model_no=model["model_no"])
        selected=match_serial({**value,"write_to_plc":True},serial,barcode)
        result.update(program=selected["program"],program_value=selected["program_value"],
                      status="matched",message="Model and saved drive program matched")
    except BarcodeRejected as exc:
        result.update(status="rejected",message=str(exc))
    events={"serial":serial}
    if selected:events.update({MODEL_BINDING:selected["model_no"],PROGRAM_BINDING:selected["program_value"]})
    else:events[MODEL_BINDING]=-1
    if selected and ack_required:events["pc_ack"]=1
    try:
        require_bindings(mapping)
        operations=prepare_events(events)
        events=expand_serial_events(mapping,events)
        if {group for group,_ in operations}!=set(events):raise ValueError("Missing serial, model/program or acknowledgement mapping")
        for group,transfers in operations:
            for transfer in transfers:
                result["fields"].append({"source":group,"address":transfer.address,"value":events[group],"words":list(transfer.payload)})
    except (ValueError,RuntimeError) as exc:
        result.update(status="mapping_error",message=str(exc),fields=[])
    return result
