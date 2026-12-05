"""Read-only I/O diagnostics for the simulator's cached input and write memory.

I/O labels are engineering mappings, not proof of physical channel wiring.
Never issue a PLC read/write or synthesize zero for an unavailable channel.
"""
import json
import math
from copy import deepcopy
from .plc_blocks import BlockPlan, WIDTHS, address
from .plc_transactions import split_address

GROUPS = ("DI", "DO", "AI", "AO")
ANALOG = ("int16", "uint16", "int32", "uint32", "real32")
FIELDS = {"group","name","address","type","scale","offset","unit","word_order"}

def defaults(sim_plc,profile):
    def row(group,name,addr,kind,unit=""):
        return {"group":group,"name":name,"address":addr,"type":kind,
                "scale":1.0,"offset":0.0,"unit":unit,"word_order":"low_first"}
    # Canonical simulated control flags; these are not hardware input terminals.
    rows=[row("DI","Sequence active","D1630","boolean"),
          row("DI","Simulator connected","D1639","boolean")]
    units={t["id"]:t["unit"] for t in profile["tags"]}
    labels={t["id"]:t["label"] for t in profile["tags"]}
    t=sim_plc.plan.telegram
    for f in t.fields:
        if f.kind=="real32" and f.count==1:
            item=row("AI",labels.get(f.name,f.name),"D"+str(address(t.start)+f.offset),f.kind,units.get(f.name,""))
            item["word_order"]=f.word_order
            rows.append(item)
    # Only mapped Boolean command memory; no invented physical AO channel.
    for r in sim_plc.mapping["rows"]:
        if r["sheet"]=="PCWrite" and r["type"]=="boolean" and r["count"]==1:
            rows.append(row("DO",r["name"]+" (command memory)",r["address"],"boolean"))
    return rows[:512]

def validate(rows):
    if not isinstance(rows,list) or len(rows)>512:
        raise ValueError("Maximum 512 I/O channels")
    seen=set()
    for r in rows:
        if not isinstance(r,dict) or set(r)!=FIELDS or r["group"] not in GROUPS:
            raise ValueError("Invalid I/O mapping row")
        g,name,kind=r["group"],r["name"],r["type"]
        if not isinstance(name,str) or not name.strip() or len(name)>128 or (g,name.strip().casefold()) in seen:
            raise ValueError("Invalid or duplicate channel name")
        seen.add((g,name.strip().casefold()))
        dev,start=split_address(r["address"])
        if g in ("DI","DO"):
            if kind!="boolean" or (g=="DI" and dev!="D") or (g=="DO" and dev!="M"):
                raise ValueError("Simulator DI uses cached D flags; DO uses M bit memory")
        elif kind not in ANALOG or dev!="D":
            raise ValueError("Analog channels require a numeric D-word type")
        if g in ("DI","AI") and not 1600<=start<=1800-WIDTHS.get(kind,1):
            raise ValueError("Input channel must fit cached D1600[200]")
        if r["word_order"] not in ("low_first","high_first"):
            raise ValueError("Invalid word order")
        if any(type(r[k]) not in (int,float) or not -1e12<=r[k]<=1e12 for k in ("scale","offset")):
            raise ValueError("Invalid scaling")
        if not isinstance(r["unit"],str) or len(r["unit"])>32:
            raise ValueError("Invalid unit")
    return deepcopy(rows)

class IODiagnostics:
    def __init__(self,path,sim_plc,profile):
        self.path=path
        self.profile=profile
        self.config=validate(json.loads(path.read_text(encoding="utf8"))) if path.exists() else None
        self.plans={}

    def mapping(self,sim_plc):
        return deepcopy(self.config) if self.config is not None else defaults(sim_plc,self.profile)

    def save(self,rows):
        checked=validate(rows)
        tmp=self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(checked,indent=2,allow_nan=False),encoding="utf8")
        tmp.replace(self.path)
        self.config=checked
        self.plans.clear()
        return deepcopy(checked)

    def read(self,sim_plc,telegram,good,group_quality=None):
        groups={g:[] for g in GROUPS}
        for r in ([] if getattr(sim_plc,"real",False) else self.mapping(sim_plc)):
            g,kind=r["group"],r["type"]
            dev,start=split_address(r["address"])
            n=WIDTHS.get(kind,1)
            raw=None;value=None;quality="stale" if not good else "unavailable"
            if good:
                if g in ("DI","AI"):
                    words=telegram.get("telegram_words",[])
                    data=words[start-1600:start-1600+n]
                else:
                    data=[sim_plc.memory.get((dev,start+i)) for i in range(n)]
                if len(data)==n and all(v is not None for v in data):
                    raw=data
                    if kind=="boolean":
                        if data[0] in (0,1):value=bool(data[0])
                    else:
                        key=(r["address"],kind,r["word_order"])
                        plan=self.plans.get(key)
                        if plan is None:
                            if len(self.plans)>=512:self.plans.clear()
                            plan=BlockPlan.compile({"start":r["address"],"count":n,"word_order":r["word_order"],
                                "fields":[{"name":"value","address":r["address"],"type":kind}]})
                            self.plans[key]=plan
                        try:decoded=plan.decode(data)["value"]
                        except ValueError:decoded=None
                        if decoded is not None:
                            scaled=decoded*r["scale"]+r["offset"]
                            if math.isfinite(scaled):value=scaled
                    quality="good" if value is not None else "invalid"
            groups[g].append({**r,"raw":raw,"value":value,"quality":quality})
        # The active PLC tag map takes precedence for configured DI/DO groups.
        # Keep the legacy diagnostics configuration for groups without active tags.
        active = {**getattr(sim_plc,"digital_cache",{}),**getattr(sim_plc,"analog_cache",{})}
        plan=getattr(sim_plc,"plan",None)
        configured=set(getattr(getattr(plan,"digital",None),"arrays",{}))|set(getattr(getattr(plan,"analog",None),"configured",()))
        units={t["id"]:t["unit"] for t in self.profile["tags"]}
        for group in GROUPS:
            if active.get(group) or group in configured:
                quality=group_quality[group]["quality"] if group_quality is not None else ("good" if good else "stale")
                groups[group] = deepcopy(active.get(group,[])) if quality=="good" else [
                    {**row, "raw": None, "value": None, "quality": quality} for row in active.get(group,[])
                ]
                if group in ("AI","AO"):
                    for row in groups[group]:row["unit"]=units.get(row.get("source"),row.get("unit",""))
        return groups
