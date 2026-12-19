"""Read-only analog feedback array decoding from the common acquisition cache."""
from .plc_blocks import BlockPlan, WIDTHS, address

GROUPS=("AI","AO")

class AnalogReadPlan:
    def __init__(self, config, rows):
        self.plans={}
        self.channels=[]
        self.points=set()
        self.configured=set()
        for group in GROUPS:
            key=group.lower()
            if key in config:
                plan=BlockPlan.compile(config[key])
                self.plans[group]=plan
                self.configured.add(group)
                self.points.update(("D",address(plan.start)+i) for i in range(plan.count))
            names=set()
            for row in rows:
                if row["sheet"]!=group:continue
                self.configured.add(group)
                name=row["name"].strip()
                if name.casefold() in names:raise ValueError("Duplicate analog channel")
                names.add(name.casefold())
                if row["type"] not in WIDTHS or row["count"]!=1:
                    raise ValueError("AI/AO requires scalar numeric type")
                if key in config:
                    b=self.plans[group]
                    start=address(b.start)+row["index"]
                    order=config[key]["word_order"]
                else:
                    start=address(row["address"]);order="low_first"
                width=WIDTHS[row["type"]]
                if start+width>1<<24:raise ValueError("Analog address exceeds range")
                addr=f"D{start}"
                plan=BlockPlan.compile({"start":addr,"count":width,"word_order":order,
                    "fields":[{"name":"value","address":addr,"type":row["type"]}]})
                self.points.update(("D",start+i) for i in range(width))
                self.channels.append((group,name,row["source"],addr,start,width,order,row["type"],plan))
        if len(self.channels)>512:raise ValueError("Maximum 512 analog channels")

    def decode(self, cache, good=True, units=None):
        groups={g:[] for g in GROUPS}
        for group,name,source,addr,start,width,order,kind,plan in self.channels:
            raw=[cache.get(("D",start+i)) for i in range(width)] if good else None
            value=None;quality="stale" if not good else "unavailable"
            if raw is not None and all(v is not None for v in raw):
                try:value=plan.decode(raw)["value"]
                except ValueError:pass
                quality="good" if value is not None else "invalid"
            else:raw=None
            groups[group].append(dict(group=group,name=name,address=addr,type=kind,scale=1.0,offset=0.0,
                 unit=(units or {}).get(source or name,""),word_order=order,source=source,raw=raw,value=value,quality=quality))
        return groups
