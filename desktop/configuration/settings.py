"""Validated and atomically persisted per-project simulator settings."""
import json
from pathlib import Path
from copy import deepcopy
from ..operator.popup_config import normalize_popups
from ..operator import plc_barcode

DEFAULTS = {
    "regular": {"enabled": True, "interval_ms": 100, "max_mb": 100, "post_sec": 2, "folder": "regular"},
    "critical": {"enabled": True, "interval_ms": 1000, "max_mb": 100, "post_sec": 5, "folder": "critical"},
    "barcode": {"scanner_enabled": True, "default_serial": "", "profile_download": True, "combined_timestamp": False, "port": "", "baud": 9600, "scan_order": "part_serial", "mapping": {}, "serial_start": 0, "serial_length": 0, "parity": "N", "stopbits": 1, "bytesize": 8, "dtr": True, "rts": True, **plc_barcode.DEFAULTS},
    "recipes": {"DEMO": {"profile": [1000, 200], "setup": [1, 2], "calibration": [1.0, 0.0], "trip_limits": {"minimum": [0.0,0.0], "maximum": [100.0,100.0], "enabled": [True,True]}}},
    "popups": [{"id": 105, "trigger": "popup_id", "value": 105, "title": "Component inspection",
                "message": "Verify the component mounting", "blink": True, "media": "", "parameters": ["speed","pressure"],
                "buttons": [{"label": "OK", "display_label": "Confirm mounting", "address": "SIM.OK", "value": True},{"label": "Reject", "address": "SIM.REJECT", "value": True}]}],
    "tags": [],
}
def validate(config):
    """Reject invalid periods, paths, oversized memory windows and unsafe simulator destinations."""
    config=deepcopy(config)
    if set(config) != set(DEFAULTS):
        raise ValueError("Configuration keys do not match schema")
    for name in ("regular","critical"):
        c=config[name]
        if set(c)!=set(DEFAULTS[name]) or type(c["enabled"]) is not bool:
            raise ValueError("Invalid log settings")
        for key,lo,hi in (("interval_ms",20,60000),("max_mb",1,4096),("post_sec",0,3600)):
            if type(c[key]) is not int or not lo<=c[key]<=hi:
                raise ValueError("Invalid "+name+" "+key)
        folder=c["folder"]
        if isinstance(folder,str) and folder.casefold() in {"regular_archive","reports","automatic-output-jobs"}:
            raise ValueError("Reserved log folder")
        if not isinstance(folder,str) or not folder or Path(folder).is_absolute() or len(Path(folder).parts)!=1 or folder in (".","..") or "/" in folder or "\\" in folder:
            raise ValueError("Use a simple relative log folder")
    c=config["critical"]
    # Keep the ring bounded; conservative estimate covers this simulator's numeric channels.
    count=3600000//c["interval_ms"]+2
    if count>200000 or count*1024>c["max_mb"]*1024**2:
        raise ValueError("Critical retention exceeds configured capacity")
    b=config["barcode"]
    for key,value in DEFAULTS["barcode"].items():b.setdefault(key,deepcopy(value))
    for key in ("scanner_enabled","profile_download","combined_timestamp","dtr","rts"):
        if type(b[key]) is not bool:raise ValueError("Invalid barcode workflow option: "+key)
    if not isinstance(b["default_serial"],str) or len(b["default_serial"])>100 or any(ord(c)<32 for c in b["default_serial"]):
        raise ValueError("Invalid default serial number")
    b["default_serial"]=b["default_serial"].strip()
    if not b["scanner_enabled"] and (b["scan_order"]!="serial" or not b["default_serial"]):
        raise ValueError("Scanner disabled requires serial-only mode and a default serial number")
    if b["parity"] not in ("N","E","O") or b["stopbits"] not in (1,2) or b["bytesize"] not in (7,8):raise ValueError("Invalid serial framing")
    if any(type(b[k]) is not int or not 0<=b[k]<=100 for k in ("serial_start","serial_length")):raise ValueError("Invalid serial extraction")
    if b["scan_order"] not in ("serial","part_serial") or type(b["baud"]) is not int or not 300<=b["baud"]<=115200:
        raise ValueError("Invalid barcode settings")
    plc_barcode.validate_source(b)
    if not isinstance(b["mapping"],dict) or not isinstance(config["recipes"],dict) or not config["recipes"]:
        raise ValueError("Invalid recipe mapping")
    if any(v not in config["recipes"] for v in b["mapping"].values()):
        raise ValueError("Unknown mapped recipe")
    for recipe in config["recipes"].values():
        if not isinstance(recipe,dict) or not {"profile","setup","calibration"}<=set(recipe) or set(recipe)-{"profile","setup","calibration","trip_limits","profile_labels"}:
            raise ValueError("Recipe groups required")
        if "profile_labels" in recipe:
            labels=recipe["profile_labels"]
            if not isinstance(labels,dict) or any(not isinstance(k,str) or not isinstance(v,str) or not v.strip() or len(v)>128 for k,v in labels.items()):
                raise ValueError("Invalid profile parameter labels")
        if not all(isinstance(x,(int,float,bool,str,list,dict)) for x in recipe.values()):
            raise ValueError("Invalid recipe data")
    config["popups"] = normalize_popups(config["popups"])
    from ..plc.tag_workbook import validate_tags
    validate_tags(config["tags"])
    json.dumps(config,allow_nan=False)
    return deepcopy(config)

class Settings:
    def __init__(self,root):
        self.path=Path(root)/"settings.json"
        self.value=validate(json.loads(self.path.read_text(encoding="utf8")) if self.path.exists() else validate(DEFAULTS))
    def save(self,value):
        value=validate(value)
        temp=self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(value,indent=2),encoding="utf8")
        temp.replace(self.path)
        self.value=value
        return value
