"""Validated and atomically persisted per-project simulator settings."""
import json
from pathlib import Path
from copy import deepcopy

DEFAULTS = {
    "regular": {"enabled": True, "interval_ms": 100, "max_mb": 100, "post_sec": 2, "folder": "regular"},
    "critical": {"enabled": True, "interval_ms": 1000, "max_mb": 100, "post_sec": 5, "folder": "critical"},
    "barcode": {"port": "", "baud": 9600, "scan_order": "part_serial", "mapping": {}, "serial_start": 0, "serial_length": 0, "parity": "N", "stopbits": 1, "bytesize": 8},
    "recipes": {"DEMO": {"profile": [1000, 200], "setup": [1, 2], "calibration": [1.0, 0.0], "trip_limits": {"minimum": [0.0,0.0], "maximum": [100.0,100.0], "enabled": [True,True]}}},
    "popups": [{"id": 105, "trigger": "popup_id", "value": 105, "title": "Component inspection",
                "message": "Verify the component mounting", "blink": True, "media": "", "parameters": ["speed","pressure"],
                "buttons": [{"label": "OK", "address": "SIM.OK", "value": True},{"label": "Reject", "address": "SIM.REJECT", "value": True}]}],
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
        if not isinstance(folder,str) or not folder or Path(folder).is_absolute() or len(Path(folder).parts)!=1 or folder in (".","..") or "/" in folder or "\\" in folder:
            raise ValueError("Use a simple relative log folder")
    c=config["critical"]
    # Keep the ring bounded; conservative estimate covers this simulator's numeric channels.
    count=3600000//c["interval_ms"]+2
    if count>200000 or count*1024>c["max_mb"]*1024**2:
        raise ValueError("Critical retention exceeds configured capacity")
    b=config["barcode"]
    for key,value in DEFAULTS["barcode"].items():b.setdefault(key,deepcopy(value))
    if b["parity"] not in ("N","E","O") or b["stopbits"] not in (1,2) or b["bytesize"] not in (7,8):raise ValueError("Invalid serial framing")
    if any(type(b[k]) is not int or not 0<=b[k]<=100 for k in ("serial_start","serial_length")):raise ValueError("Invalid serial extraction")
    if b["scan_order"] not in ("serial","part_serial") or type(b["baud"]) is not int or not 300<=b["baud"]<=115200:
        raise ValueError("Invalid barcode settings")
    if not isinstance(b["mapping"],dict) or not isinstance(config["recipes"],dict) or not config["recipes"]:
        raise ValueError("Invalid recipe mapping")
    if any(v not in config["recipes"] for v in b["mapping"].values()):
        raise ValueError("Unknown mapped recipe")
    for recipe in config["recipes"].values():
        if not isinstance(recipe,dict) or not {"profile","setup","calibration"}<=set(recipe) or set(recipe)-{"profile","setup","calibration","trip_limits"}:
            raise ValueError("Recipe groups required")
        if not all(isinstance(x,(int,float,bool,str,list,dict)) for x in recipe.values()):
            raise ValueError("Invalid recipe data")
    seen=set()
    for p in config["popups"]:
        key=(p["trigger"],p["value"])
        if p["trigger"] not in ("popup_id","step") or type(p["value"]) is not int or key in seen:
            raise ValueError("Invalid or duplicate popup trigger")
        seen.add(key)
        if any(not str(b["address"]).startswith("SIM.") for b in p["buttons"]):
            raise ValueError("Only simulator write addresses are allowed")
        if p.get("media") and not str(p["media"]).startswith("/assets/"):
            raise ValueError("Only bundled local media supported")
    from .tag_workbook import validate_tags
    validate_tags(config["tags"])
    json.dumps(config,allow_nan=False)
    return deepcopy(config)

class Settings:
    def __init__(self,root):
        self.path=Path(root)/"settings.json"
        self.value=validate(json.loads(self.path.read_text(encoding="utf8")) if self.path.exists() else DEFAULTS)
    def save(self,value):
        value=validate(value)
        temp=self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(value,indent=2),encoding="utf8")
        temp.replace(self.path)
        self.value=value
        return value
