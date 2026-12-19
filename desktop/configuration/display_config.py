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

def parameter_catalog(profile,mapping,*,real=False):
    """Use scalar Telegram bindings, not unrelated profile/demo signals."""
    known={t["id"]:t for t in profile["tags"]}
    result=[];seen=set()
    rows=sorted((r for r in mapping["rows"] if r["sheet"]=="Telegram" and r["count"]==1),
                key=lambda r:r.get("index",0))
    for row in rows:
        name=row["name"];source=row["source"] or name
        if real and source in ("pc_command_no_id","pc_command_no_ack"):source="pc_command"
        key=source if real and source in known else name
        if key in seen:continue
        seen.add(key)
        meta=known.get(key,known.get(source,known.get(name,{})))
        result.append({"id":key,"label":meta.get("label",name) if name==source else name,
                       "unit":meta.get("unit",""),"mapped_name":name,"type":row["type"],
                       "index":row.get("index")})
    return result

def restrict(kind,value,allowed):
    """Keep valid saved slots/scales; do not write or delete legacy files."""
    value=deepcopy(value)
    if kind=="digital":
        for page in value.get("pages",[]):
            for i,slot in enumerate(page.get("slots",[])):
                if slot.get("tag") and slot["tag"] not in allowed:page["slots"][i]=empty_slot()
    else:
        value["plots"]=[p for p in value.get("plots",[]) if p.get("tag") in allowed]
    return value

def defaults(profile):
    slots = [{**empty_slot(),"tag":tag} for tag in profile["digital"]]
    slots.extend(empty_slot() for _ in range(SLOTS-len(slots)))
    plots = [{"tag":p["tag"],"alias":"","minimum":0,"maximum":p["max"],
              "color":p["color"],"enabled":True,"limit_minimum":None,"limit_maximum":None} for p in profile["trend"]]
    return {"digital":{"pages":[{"name":"Page 1","slots":slots}]},
            "trend":{"x_axis":"time","plots":plots,"y_axes":{}}}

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
        value.setdefault("y_axes",{})
        # Existing plot minimum/maximum were graph scales, not alarm limits.
        for plot in value.get("plots",[]) if isinstance(value.get("plots"),list) else []:
            if isinstance(plot,dict):
                plot.setdefault("limit_minimum",None)
                plot.setdefault("limit_maximum",None)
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
        if not isinstance(value,dict) or set(value)!={"x_axis","plots","y_axes"} or value["x_axis"] not in ("time","elapsed") or not isinstance(value["plots"],list) or len(value["plots"])>MAX_PLOTS:
            raise ValueError("Configure up to 12 trend plots")
        axes=value["y_axes"]
        if not isinstance(axes,dict) or len(axes)>MAX_PLOTS:
            raise ValueError("Invalid Y-axis settings")
        for unit, bounds in axes.items():
            if (not isinstance(unit,str) or len(unit)>80 or not isinstance(bounds,dict)
                    or set(bounds)!={"minimum","maximum"} or not all(finite(v) for v in bounds.values())
                    or bounds["minimum"]>=bounds["maximum"]):
                raise ValueError("Manual Y-axis minimum must be below its maximum")
        for p in value["plots"]:
            common(p,{"tag","alias","minimum","maximum","color","enabled","limit_minimum","limit_maximum"})
            lo,hi=p["limit_minimum"],p["limit_maximum"]
            if any(v is not None and not finite(v) for v in (lo,hi)) or (lo is not None and hi is not None and lo>=hi):
                raise ValueError("Invalid trend signal limits")
            if p["minimum"] is None or p["maximum"] is None:
                raise ValueError("Trend requires both scale limits")
            if not isinstance(p["color"],str) or not re.fullmatch(r"#[0-9a-fA-F]{6}",p["color"]) or type(p["enabled"]) is not bool:
                raise ValueError("Invalid trend colour or visibility")
    else:
        raise ValueError("Unknown display type")
    return deepcopy(value)

class DisplayConfig:
    def __init__(self,root,profile,catalog=None):
        self.root=Path(root)
        self.bind(profile,catalog)

    def bind(self,profile,catalog=None):
        self.catalog=deepcopy(catalog if catalog is not None else profile["tags"])
        allowed={t["id"] for t in self.catalog}
        self.profile={**profile,"tags":self.catalog,
                      "digital":[t for t in profile["digital"] if t in allowed],
                      "trend":[p for p in profile["trend"] if p["tag"] in allowed]}
        self.values=defaults(self.profile)
        for kind in self.values:
            path=self.path(kind)
            value=json.loads(path.read_text(encoding="utf8")) if path.exists() else self.values[kind]
            value=normalize(kind,value)
            if catalog is not None:value=restrict(kind,value,allowed)
            self.values[kind]=validate(kind,value,self.profile)

    def path(self,kind):
        if kind not in ("digital","trend"):
            raise ValueError("Unknown display type")
        return self.root/(kind+"-display.json")

    def save(self,kind,value):
        path=self.path(kind)
        checked=validate(kind,normalize(kind,value) if kind=="trend" else value,self.profile)
        temp=path.with_suffix(".tmp")
        temp.write_text(json.dumps(checked,indent=2,allow_nan=False),encoding="utf8")
        temp.replace(path)
        self.values[kind]=checked
        return deepcopy(checked)
