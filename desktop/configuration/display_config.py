"""Project-local display configuration. Visual limits never change PLC control or fault logic."""
import json
import math
import re
from copy import deepcopy
from pathlib import Path

SLOTS = 25
MAX_PAGES = 10
MAX_PLOTS = 12

def empty_slot():
    return {"tag":"","alias":"","minimum":None,"maximum":None,"decimals":2,
            "background":"#163c35","text_color":"#8ee3b3"}

def defaults(profile):
    slots = [{**empty_slot(),"tag":tag} for tag in profile["digital"]]
    slots.extend(empty_slot() for _ in range(SLOTS-len(slots)))
    plots = [{"tag":p["tag"],"alias":"","minimum":0,"maximum":p["max"],
              "color":p["color"],"enabled":True} for p in profile["trend"]]
    return {"digital":{"pages":[{"name":"Page 1","slots":slots}]},
            "trend":{"x_axis":"time","plots":plots}}

def normalize(kind,value):
    """Upgrade persisted display files from earlier UI schemas."""
    value=deepcopy(value)
    if kind=="digital" and isinstance(value,dict):
        for page in value.get("pages",[]):
            for slot in page.get("slots",[]):
                slot.setdefault("background","#163c35")
                slot.setdefault("text_color","#8ee3b3")
    elif kind=="trend" and isinstance(value,dict):
        value.setdefault("x_axis","time")
    return value

def finite(value):
    return type(value) in (int,float) and abs(value)<=1e30 and math.isfinite(value)

def validate(kind,value,profile):
    tags = {t["id"] for t in profile["tags"]}
    def common(row,keys,empty=False):
        if not isinstance(row,dict) or set(row)!=keys:
            raise ValueError("Invalid parameter fields")
        if not isinstance(row["tag"],str) or (row["tag"] not in tags and not (empty and row["tag"]=="")):
            raise ValueError("Unknown display parameter")
        if not isinstance(row["alias"],str) or len(row["alias"])>100:
            raise ValueError("Alias exceeds 100 characters")
        lo,hi=row["minimum"],row["maximum"]
        if any(v is not None and not finite(v) for v in (lo,hi)):
            raise ValueError("Invalid numeric limit")
        if lo is not None and hi is not None and lo>=hi:
            raise ValueError("Minimum must be below maximum")
    if kind=="digital":
        if not isinstance(value,dict) or set(value)!={"pages"} or not isinstance(value["pages"],list) or not 1<=len(value["pages"])<=MAX_PAGES:
            raise ValueError("Configure 1–10 digital pages")
        seen=set()
        for p in value["pages"]:
            if not isinstance(p,dict) or set(p)!={"name","slots"}:
                raise ValueError("Invalid page")
            n=p["name"]
            if not isinstance(n,str) or not n.strip() or len(n)>40 or n.strip().casefold() in seen:
                raise ValueError("Page names must be unique and contain 1–40 characters")
            seen.add(n.strip().casefold())
            if not isinstance(p["slots"],list) or len(p["slots"])!=SLOTS:
                raise ValueError("Exactly 25 indicators per page")
            for slot in p["slots"]:
                common(slot,{"tag","alias","minimum","maximum","decimals","background","text_color"},True)
                if type(slot["decimals"]) is not int or not 0<=slot["decimals"]<=6:
                    raise ValueError("Decimals must be 0–6")
                if any(not isinstance(slot[key],str) or not re.fullmatch(r"#[0-9a-fA-F]{6}",slot[key]) for key in ("background","text_color")):
                    raise ValueError("Invalid digital display colour")
    elif kind=="trend":
        if not isinstance(value,dict) or set(value)!={"x_axis","plots"} or value["x_axis"] not in ("time","elapsed") or not isinstance(value["plots"],list) or len(value["plots"])>MAX_PLOTS:
            raise ValueError("Configure up to 12 trend plots")
        for p in value["plots"]:
            common(p,{"tag","alias","minimum","maximum","color","enabled"})
            if p["minimum"] is None or p["maximum"] is None:
                raise ValueError("Trend requires both scale limits")
            if not isinstance(p["color"],str) or not re.fullmatch(r"#[0-9a-fA-F]{6}",p["color"]) or type(p["enabled"]) is not bool:
                raise ValueError("Invalid trend colour or visibility")
    else:
        raise ValueError("Unknown display type")
    return deepcopy(value)

class DisplayConfig:
    def __init__(self,root,profile):
        self.root=Path(root)
        self.profile=profile
        self.values=defaults(profile)
        for kind in self.values:
            path=self.path(kind)
            value=json.loads(path.read_text(encoding="utf8")) if path.exists() else self.values[kind]
            self.values[kind]=validate(kind,normalize(kind,value),profile)

    def path(self,kind):
        if kind not in ("digital","trend"):
            raise ValueError("Unknown display type")
        return self.root/(kind+"-display.json")

    def save(self,kind,value):
        path=self.path(kind)
        checked=validate(kind,value,self.profile)
        temp=path.with_suffix(".tmp")
        temp.write_text(json.dumps(checked,indent=2,allow_nan=False),encoding="utf8")
        temp.replace(path)
        self.values[kind]=checked
        return deepcopy(checked)
