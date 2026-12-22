"""Project model catalog and deterministic serial-number matching."""
import json
import hashlib
from pathlib import Path
from desktop.plc.plc_transactions import split_address

MODEL_BINDING="model_no"
PROGRAM_BINDING="drive_program_no"
PROGRAM_ALIAS="prg_no"
MODEL_EVENTS=(MODEL_BINDING,PROGRAM_BINDING)
ADAPTER_BINDING="adapter_selection"
MAX_ADAPTERS=960
DEFAULT={"models":[],"write_to_plc":False,"selected":None}

def label(value,what):
    if not isinstance(value,str) or not value.strip() or len(value.strip())>100 or any(ord(c)<32 or ord(c)==127 for c in value):
        raise ValueError("Enter a valid "+what)
    return value.strip()

def real_number(value,what):
    # Drive/model indices are integral REAL32 values with lossless representation.
    if type(value) is not int or not 0<=value<=65535:raise ValueError(what+" must be an integer from 0 to 65535")
    return value

def normalize_adapter_names(names):
    if not isinstance(names,list) or not 1<=len(names)<=MAX_ADAPTERS:
        raise ValueError("Import 1–960 adapter names")
    result=[label(name,"adapter name") for name in names]
    if len({name.casefold() for name in result})!=len(result):raise ValueError("Duplicate adapter name")
    return result

def normalize_adapter_selection(values,count):
    if not isinstance(values,list) or len(values)!=count or any(type(v) is not bool for v in values):
        raise ValueError("Select adapters using exactly "+str(count)+" Boolean checkboxes")
    return list(values)

def normalize_models(models):
    if not isinstance(models,list) or len(models)>500:raise ValueError("Invalid model list (maximum 500)")
    result=[];names=set();patterns=set()
    for row in models:
        if not isinstance(row,dict) or set(row)-{"adapter_selection"}!={"name","model_no","pattern","match_mode","programs","preferred"}:raise ValueError("Model, number, serial pattern and drive programs required")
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
        item={"name":name,"model_no":model_no,"pattern":pattern,"match_mode":mode,"programs":options,"preferred":preferred}
        if "adapter_selection" in row:
            bits=row["adapter_selection"]
            if not isinstance(bits,list) or not 1<=len(bits)<=MAX_ADAPTERS:raise ValueError("Invalid saved adapter selection")
            item["adapter_selection"]=normalize_adapter_selection(bits,len(bits))
        result.append(item)
    return result

def selection(models,name,program):
    for item in models:
        if item["name"]==name:
            for p in item["programs"]:
                if p["label"]==program:
                    selected={"model":name,"model_no":item["model_no"],"program":program,"program_value":p["value"]}
                    if "adapter_selection" in item:selected["adapter_selection"]=list(item["adapter_selection"])
                    return selected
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
    if value.get("adapter_names") and "adapter_selection" not in model:
        raise BarcodeRejected("Save the adapter selection for model "+model["name"]+" before scanning")
    return selection([model],model["name"],model["preferred"])

def plc_values(selected,mapping):
    require_bindings(mapping)
    result={MODEL_BINDING:selected["model_no"],PROGRAM_BINDING:selected["program_value"]}
    configured=any(r["sheet"]=="PCWrite" and (r["source"] or r["name"])==ADAPTER_BINDING for r in mapping["rows"])
    if ADAPTER_BINDING in selected:
        bits=selected[ADAPTER_BINDING];row=adapter_binding(mapping)
        if not row or row["count"]!=len(bits):raise ValueError("Map adapter_selection in PLC write as M Boolean with count matching the Excel adapter list")
        bits=normalize_adapter_selection(bits,row["count"])
        result[ADAPTER_BINDING]=bits[0] if len(bits)==1 else bits
    elif configured:raise ValueError("Adapter mapping exists but no adapter selection is saved for this model")
    return result

def normalize(value):
    if not isinstance(value,dict) or set(value)-{"adapter_names"}!=set(DEFAULT) or type(value["write_to_plc"]) is not bool:raise ValueError("Invalid model catalog")
    models=normalize_models(value["models"])
    names=normalize_adapter_names(value["adapter_names"]) if "adapter_names" in value else []
    for model in models:
        if "adapter_selection" in model:
            if not names:raise ValueError("Import adapter names before saving selections")
            normalize_adapter_selection(model["adapter_selection"],len(names))
    selected=value["selected"]
    if selected is not None:
        if not isinstance(selected,dict) or set(selected)-{"adapter_selection"}!={"model","model_no","program","program_value"}:raise ValueError("Invalid saved model selection")
        selected=selection(models,selected["model"],selected["program"])
    result={"models":models,"write_to_plc":value["write_to_plc"],"selected":selected}
    if names:result["adapter_names"]=names
    return result

def revision(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode("utf8")).hexdigest()

class ModelCatalog:
    def __init__(self,root):self.path=Path(root)/"model-catalog.json"
    def read(self):return normalize(json.loads(self.path.read_text(encoding="utf8")) if self.path.exists() else DEFAULT)
    def display_order(self,value=None):
        """A separate display-only preference; never reorder the PLC adapter master."""
        names=(self.read() if value is None else value).get("adapter_names",[])
        path=self.path.with_name("adapter-mimic-layout.json")
        try:order=json.loads(path.read_text(encoding="utf8"))
        except (OSError,ValueError):return list(names)
        if not isinstance(order,list) or any(not isinstance(n,str) for n in order) or len(order)!=len(names) or set(order)!=set(names):
            return list(names)
        return order
    def save_display_order(self,names,order):
        current=self.read().get("adapter_names",[])
        if names!=current:raise ValueError("Adapter master changed; refresh the model window")
        if not isinstance(order,list) or any(not isinstance(n,str) for n in order) or len(order)!=len(current) or set(order)!=set(current):
            raise ValueError("Select each adapter exactly once")
        path=self.path.with_name("adapter-mimic-layout.json")
        temp=path.with_suffix(".tmp")
        temp.write_text(json.dumps(order,ensure_ascii=False,indent=2),encoding="utf8")
        temp.replace(path)
        return list(order)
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
        return self.save({**current,"models":models,"write_to_plc":write_to_plc,"selected":selected})
    def select(self,current,selected):
        if current.get("adapter_names"):
            normalize_adapter_selection(selected.get("adapter_selection"),len(current["adapter_names"]))
        values=[{**m,"preferred":selected["program"],**({"adapter_selection":selected["adapter_selection"]} if "adapter_selection" in selected else {})} if m["name"]==selected["model"] else m for m in current["models"]]
        return self.save({**current,"models":values,"selected":selected})

    def import_adapters(self,previous,names):
        current=self.read()
        if previous!=revision(current):raise ValueError("Model catalog changed; reload before importing")
        names=normalize_adapter_names(names)
        if names==current.get("adapter_names"):return current
        # Changed index order invalidates saved bit choices; never shift old selections.
        models=[{k:v for k,v in m.items() if k!="adapter_selection"} for m in current["models"]]
        selected=current["selected"]
        if selected:selected={k:v for k,v in selected.items() if k!="adapter_selection"}
        return self.save({**current,"adapter_names":names,"models":models,"selected":selected})

def adapter_binding(mapping):
    rows=[r for r in mapping["rows"] if r["sheet"]=="PCWrite" and (r["source"] or r["name"])==ADAPTER_BINDING]
    if len(rows)!=1:return None
    r=rows[0]
    try:device,start=split_address(r["address"])
    except ValueError:return None
    if device!="M" or r["type"]!="boolean" or type(r["count"]) is not int or not 1<=r["count"]<=MAX_ADAPTERS or start+r["count"]>1<<24:return None
    return {"address":r["address"],"count":r["count"],"type":r["type"],"source":ADAPTER_BINDING}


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
    if not selected:events[MODEL_BINDING]=-1
    if selected and ack_required:events["pc_ack"]=1
    try:
        require_bindings(mapping)
        if selected:
            ack=events.pop("pc_ack",None)
            events.update(plc_values(selected,mapping))
            if ack is not None:events["pc_ack"]=ack
        operations=prepare_events(events)
        events=expand_serial_events(mapping,events)
        if {group for group,_ in operations}!=set(events):raise ValueError("Missing serial, model/program or acknowledgement mapping")
        for group,transfers in operations:
            for transfer in transfers:
                result["fields"].append({"source":group,"address":transfer.address,"value":events[group],"words":list(transfer.payload)})
    except (ValueError,RuntimeError) as exc:
        result.update(status="mapping_error",message=str(exc),fields=[])
    return result
