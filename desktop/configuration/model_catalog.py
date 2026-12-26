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
FAMILIES={"Standard":1,"SLD":2}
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
        if not isinstance(row,dict) or set(row)-{"adapter_selection","family","variant"}!={"name","model_no","pattern","match_mode","programs","preferred"}:raise ValueError("Model, number, serial pattern and drive programs required")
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
        if not isinstance(programs,list) or not 1<=len(programs)<=1000:raise ValueError("Enter drive program options for "+name)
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
        if "family" in row or "variant" in row:
            family=row.get("family")
            if not isinstance(family,str) or family not in FAMILIES or FAMILIES[family]!=model_no:raise ValueError("Select Standard or SLD")
            item.update(family=family,variant=label(row.get("variant"),"model variant"))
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
                    if "family" in item:selected.update(family=item["family"],variant=item["variant"])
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
    variant_mode="program_master" in value
    if not value["write_to_plc"] and not (variant_mode and value["models"]):return None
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

def normalize_program_master(programs):
    if not isinstance(programs,list) or len(programs)>1000:raise ValueError("Invalid test program master")
    values=set();labels=set();out=[]
    for p in programs:
        if not isinstance(p,dict) or set(p)!={"label","value"}:raise ValueError("Enter test program name and number")
        name=label(p["label"],"test program name");num=real_number(p["value"],"Test program number")
        if num in values or name.casefold() in labels:raise ValueError("Duplicate test program name or number")
        values.add(num);labels.add(name.casefold());out.append({"label":name,"value":num})
    return out

def migrate(value):
    """Keep legacy variant identity and numeric program selections, never guess unknown PLC models."""
    if "program_master" in value or not value["models"]:return value
    if any(m["model_no"] not in FAMILIES.values() for m in value["models"]):return value
    families={v:k for k,v in FAMILIES.items()}
    programs={};used=set()
    for m in value["models"]:
        for p in m["programs"]:
            num=p["value"]
            if num in programs:continue
            title=p["label"]
            if title.casefold() in used:title=f"Test {num}"
            while title.casefold() in used:title+=" (program)"
            used.add(title.casefold());programs[num]={"label":title,"value":num}
    models=[]
    for m in value["models"]:
        old=next((p["value"] for p in m["programs"] if p["label"]==m["preferred"]),None)
        models.append({**m,"family":families[m["model_no"]],"variant":m["name"],
                       "programs":list(programs.values()),"preferred":programs[old]["label"] if old is not None else None})
    selected=value["selected"]
    if selected:selected=selection(models,selected["model"],programs[selected["program_value"]]["label"])
    return normalize({**value,"models":models,"selected":selected,"program_master":list(programs.values())})

def normalize(value):
    if not isinstance(value,dict) or set(value)-{"adapter_names","program_master"}!=set(DEFAULT) or type(value["write_to_plc"]) is not bool:raise ValueError("Invalid model catalog")
    shared=normalize_program_master(value["program_master"]) if "program_master" in value else None
    if shared is not None:
        pairs=set();prepared=[]
        if not isinstance(value["models"],list):raise ValueError("Invalid model variants")
        for m in value["models"]:
            if not isinstance(m,dict):raise ValueError("Invalid model variant")
            family=m.get("family")
            if not isinstance(family,str) or family not in FAMILIES:raise ValueError("Select Standard or SLD for every variant")
            variant=label(m.get("variant"),"model variant")
            pair=(family,variant.casefold())
            if pair in pairs:raise ValueError("Duplicate model variant: "+variant)
            pairs.add(pair)
            preferred=m.get("preferred")
            if preferred not in [p["label"] for p in shared]:preferred=None
            prepared.append({**m,"model_no":FAMILIES[family],"programs":shared,"preferred":preferred})
        if prepared and not shared:raise ValueError("Add at least one test program")
        models=normalize_models(prepared)
    else:models=normalize_models(value["models"])
    names=normalize_adapter_names(value["adapter_names"]) if "adapter_names" in value else []
    for model in models:
        if "adapter_selection" in model:
            if not names:raise ValueError("Import adapter names before saving selections")
            normalize_adapter_selection(model["adapter_selection"],len(names))
    selected=value["selected"]
    if selected is not None:
        if not isinstance(selected,dict) or set(selected)-{"adapter_selection","family","variant"}!={"model","model_no","program","program_value"}:raise ValueError("Invalid saved model selection")
        selected=selection(models,selected["model"],selected["program"])
    result={"models":models,"write_to_plc":value["write_to_plc"],"selected":selected}
    if names:result["adapter_names"]=names
    if shared is not None:result["program_master"]=shared
    return result

def revision(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode("utf8")).hexdigest()

class ModelCatalog:
    def __init__(self,root):self.path=Path(root)/"model-catalog.json"
    def read(self):return migrate(normalize(json.loads(self.path.read_text(encoding="utf8")) if self.path.exists() else DEFAULT))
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
        value=migrate(normalize(value))
        stored=value
        if "program_master" in value:
            if self.path.exists():
                old=json.loads(self.path.read_text(encoding="utf8"))
                backup=self.path.with_name("model-catalog.legacy.json")
                if "program_master" not in old and not backup.exists():
                    backup.write_bytes(self.path.read_bytes())
            stored={**value,"models":[{k:v for k,v in m.items() if k!="programs"} for m in value["models"]]}
        temp=self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(stored,ensure_ascii=False,indent=2),encoding="utf8")
        temp.replace(self.path)
        return value
    def edit(self,previous,models,write_to_plc,program_master=None):
        current=self.read()
        if previous!=revision(current):raise ValueError("Model catalog changed; reload before saving")
        if program_master is not None:
            programs=normalize_program_master(program_master)
            value=normalize({**current,"models":models,"write_to_plc":write_to_plc,"program_master":programs,"selected":None})
            selected=current["selected"]
            if selected:
                m=next((m for m in value["models"] if m["name"]==selected["model"]),None)
                if m and m["preferred"]:value["selected"]=selection(value["models"],m["name"],m["preferred"])
            return self.save(value)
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
    from ..operator.plc_barcode import uses_plc_barcode
    plc_source=uses_plc_barcode(barcode)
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
        result.update(model=model.get("family",model["name"]),variant=model.get("variant"),model_no=model["model_no"])
        selected=match_serial({**value,"write_to_plc":True},serial,barcode)
        result.update(program=selected["program"],program_value=selected["program_value"],
                      status="matched",message="Model and saved drive program matched")
    except BarcodeRejected as exc:
        result.update(status="rejected",message=str(exc))
    events={} if plc_source else {"serial":serial}
    if not selected:events[MODEL_BINDING]=-1
    if selected and ack_required:events["pc_ack"]=1
    try:
        require_bindings(mapping)
        if selected:
            if plc_source:
                if not any(r["sheet"]=="PCWrite" and (r["source"] or r["name"])=="serial_swapped" for r in mapping["rows"]):
                    raise ValueError("Map serial_swapped in Tag config → PLC write")
                prepare_events({"serial_swapped":f"{serial}_0"})
                result["message"]+="; serial with actual repeat is generated when the master log is saved"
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
