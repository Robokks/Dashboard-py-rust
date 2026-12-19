"""Group read transaction quality, independent of decoded process values."""
from datetime import datetime,timezone
from time import monotonic
from .plc_blocks import address,checked_words
from .slmp import SLMPError
from .digital_acquisition import format_device_address

GROUPS=("Telegram","Fault","DI","DO","AI","AO","Report")

def points(block):
    return {("D",address(block.start)+i) for i in range(block.count)} if block else set()

def ranges(keys):
    result=[]
    for dev,pos in sorted(keys):
        if result and result[-1][0]==dev and result[-1][1]+result[-1][2]==pos and result[-1][2]<960:
            d,start,n=result[-1];result[-1]=(d,start,n+1)
        else:result.append((dev,pos,1))
    return result

def compile_groups(plc):
    plan=plc.plan
    groups={g:set() for g in GROUPS}
    groups["Telegram"]=points(plan.telegram);groups["Fault"]=points(plan.fault)
    for g in ("DI","DO"):
        groups[g].update((c.device,c.point) for c in plan.digital.channels if c.group==g)
        if g in plan.digital.arrays:
            dev,start,count=plan.digital.arrays[g]
            groups[g].update((dev,start+i) for i in range(count))
    for g in ("AI","AO"):
        groups[g].update(points(plan.analog.plans.get(g)))
        for group,_,_,_,start,width,*_ in plan.analog.channels:
            if group==g:groups[g].update(("D",start+i) for i in range(width))
    for block in plc.report_plans:groups["Report"].update(points(block))
    return groups

class GroupAcquisition:
    def __init__(self,groups):
        self.groups=groups
        self.cycle_failed=False
        self.status={g:{"quality":"stale" if keys else "not_configured",
                        "address":", ".join(f"{format_device_address(d,s)}[{n}]" for d,s,n in ranges(keys)),
                        "last_success":None,"last_tick":None,"read_ms":None,"error":None,
                        "points":len(keys)} for g,keys in groups.items()}
    async def acquire(self,client):
        cache={};ticks={};failed={};good_cache={}
        next_status={g:dict(s) for g,s in self.status.items()}
        # Do not publish new quality alongside the previous cycle's values.
        # Retain a failed-cycle latch until a complete subsequent cycle succeeds.
        for group,keys in self.groups.items():
            if not keys:continue
            status=next_status[group];start=monotonic()
            try:
                prior=next((failed[k] for k in sorted(keys) if k in failed),None)
                if prior is not None:raise prior
                for dev,base,count in ranges(keys-set(cache)):
                    block_keys=[(dev,base+i) for i in range(count)]
                    try:
                        data=await client.read_block(format_device_address(dev,base),count)
                        if dev=="D":data=checked_words(data,count)
                        elif not isinstance(data,(list,tuple)) or len(data)!=count or any(type(v) is not bool for v in data):
                            raise ValueError("Invalid bit block length or encoding")
                    except (OSError,EOFError,TimeoutError,SLMPError,ValueError) as exc:
                        failed.update({k:exc for k in block_keys})
                        raise
                    tick=monotonic()
                    cache.update(zip(block_keys,data));ticks.update({k:tick for k in block_keys})
                oldest=min(ticks[k] for k in keys)
                status.update(quality="good",last_tick=oldest,last_success=datetime.now(timezone.utc).isoformat(),
                              read_ms=round((monotonic()-start)*1000,3),error=None)
                good_cache.update({k:cache[k] for k in keys})
            except (OSError,EOFError,TimeoutError,SLMPError,ValueError) as exc:
                status.update(quality="invalid" if isinstance(exc,(SLMPError,ValueError)) else "stale",
                              read_ms=round((monotonic()-start)*1000,3),error=str(exc) or type(exc).__name__)
                # Revoke writes immediately, before another group reconnects.
                self.cycle_failed=True
                if hasattr(client,"allow_write"):client.allow_write=False
        self.status=next_status
        self.cycle_failed=any(s["quality"] not in ("good","not_configured") for s in next_status.values())
        return good_cache
    def snapshot(self,connected,timeout_s):
        now=monotonic();result={}
        for group,raw in self.status.items():
            row={k:v for k,v in raw.items() if k!="last_tick"}
            age=None if raw["last_tick"] is None else max(0,(now-raw["last_tick"])*1000)
            if raw["quality"]!="not_configured" and not connected:
                row["quality"]="stale"
                row["error"]="TCP disconnected"+(" · "+raw["error"] if raw["error"] else "")
            elif raw["quality"]=="good" and (age is None or age>timeout_s*1000):
                row["quality"]="stale"
                row["error"]="Group feedback expired"
            row["age_ms"]=None if age is None else round(age,1)
            result[group]=row
        return result
