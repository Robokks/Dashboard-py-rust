"""Offline report search, statistics and SPC. No model server or generated SQL."""
from datetime import datetime,date,timedelta,timezone
from collections import Counter,defaultdict
import re
import math
import statistics
from ..configuration.shifts import IST

METRICS={
    "lh_press_position":("LH press position","mm"),
    "rh_press_position":("RH press position","mm"),
    "lh_press_load":("LH press load","N"),
    "rh_press_load":("RH press load","N"),
}
ALIASES={
    "lh_press_position":("lh_press_position","lh_servo_position","lh_bearing_press_position"),
    "rh_press_position":("rh_press_position","rh_servo_position","rh_bearing_press_position"),
    "lh_press_load":("lh_press_load","lh_servo_press_load","lh_bearing_press_load"),
    "rh_press_load":("rh_press_load","rh_servo_press_load","rh_bearing_press_load"),
    "lh_result":("lh_result","lh_press_result","lh_bearing_result","lh_ok_nok"),
    "rh_result":("rh_result","rh_press_result","rh_bearing_result","rh_ok_nok"),
    "overall_result":("overall_result","test_result","press_result","overall_ok_nok"),
}
def norm(v):
    return re.sub(r"[^a-z0-9]+","_",str(v).lower()).strip("_")
def timestamp(v):
    try:
        d=datetime.fromisoformat(v)
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(IST)
    except (TypeError,ValueError):return None
def number(v):
    return v if type(v) in (int,float) and math.isfinite(v) else None
def result(v):
    # Explicit text or configured report convention 1=OK, 0=NOT OK.
    if type(v) in (bool,int,float) and v in (0,1):return "OK" if v==1 else "NOT OK"
    if isinstance(v,str):
        s=norm(v)
        if s in ("ok","pass","passed"):return "OK"
        if s in ("not_ok","nok","fail","failed"):return "NOT OK"
    return "Not available"
def capture(data,mapping):
    return {r.get("source") or r["name"]:data[r["name"]] for r in mapping.get("rows",[]) if r.get("sheet")=="Report" and r["name"] in data}
def inspection(detail):
    g=detail["general"];start=timestamp(g.get("started"));end=timestamp(g.get("ended"))
    rows=detail.get("report",[]);last=rows[-1] if rows else {}
    values={norm(k):v for k,v in (last.get("report_sources") or last.get("report_data") or {}).items()}
    def get(k):
        return next((values[a] for a in ALIASES[k] if a in values),None)
    out={k:number(get(k)) for k in METRICS}
    out.update({k:result(get(k)) for k in ("lh_result","rh_result","overall_result")})
    if not end:out["overall_result"]="Incomplete"
    out.update({k:g.get(k) for k in ("id","serial","model","part","operator","shift","repeat_no")})
    out.update(started=start.isoformat() if start else None,ended=end.isoformat() if end else None,
               cycle_seconds=(end-start).total_seconds() if start and end and end>=start else None)
    return out
def filters(raw):
    if not isinstance(raw,dict):raise ValueError("Invalid filters")
    allowed={"from_date","to_date","serial","model","shift","operator","result","group_by","repeat_no","metric","lsl","usl"}
    if set(raw)-allowed:raise ValueError("Unknown report filter")
    out={}
    for k,v in raw.items():
        if v is None or v=="":continue
        if k in ("lsl","usl"):
            if number(v) is None:raise ValueError("Invalid specification limit")
        elif k=="repeat_no":
            if type(v) is not int or v<0:raise ValueError("Invalid repeat number")
        elif not isinstance(v,str) or len(v)>100:raise ValueError("Invalid report filter")
        if k in ("from_date","to_date"):v=date.fromisoformat(v).isoformat()
        if k=="result" and v not in ("OK","NOT OK","Not available","Incomplete"):raise ValueError("Invalid result")
        if k=="group_by" and v not in ("date","shift","model","operator"):raise ValueError("Invalid grouping")
        if k=="metric" and v not in METRICS:raise ValueError("Invalid measurement")
        out[k]=v
    if out.get("from_date","")>out.get("to_date","9999-12-31") or out.get("to_date")=="9999-12-31":raise ValueError("Invalid date range")
    if "lsl" in out and "usl" in out and out["lsl"]>=out["usl"]:raise ValueError("LSL must be below USL")
    return out

def interpret(query,previous=None,today=None):
    if not isinstance(query,str) or not query.strip() or len(query)>500:raise ValueError("Enter a report request (maximum 500 characters)")
    q=query.strip();low=q.lower();today=today or datetime.now(IST).date()
    prior=previous or {};reuse=bool(re.search(r"\b(same|current report|current summary|current spc|that report|this report|this summary|this spc)\b",low))
    f=filters(prior.get("filters",{})) if reuse else {}
    mode=prior.get("mode","reports") if reuse else "reports"
    actions=[]
    if re.search(r"\b(excel|xlsx)\b",low):actions.append("xlsx")
    if re.search(r"\bpdf\b",low):actions.append("pdf")
    if re.search(r"\bprint\b",low):actions.append("print")
    if re.search(r"\b(summary|production|statistics|average|compare|spc|trend|graph|rejection rate)\b",low):mode="summary"
    if "yesterday" in low:
        f.update(from_date=(today-timedelta(days=1)).isoformat(),to_date=(today-timedelta(days=1)).isoformat())
    elif "today" in low:f.update(from_date=today.isoformat(),to_date=today.isoformat())
    elif "last month" in low:
        end=today.replace(day=1)-timedelta(days=1);f.update(from_date=end.replace(day=1).isoformat(),to_date=end.isoformat())
    elif "this month" in low:f.update(from_date=today.replace(day=1).isoformat(),to_date=today.isoformat())
    elif "last week" in low:
        end=today-timedelta(days=today.weekday()+1);f.update(from_date=(end-timedelta(days=6)).isoformat(),to_date=end.isoformat())
    elif "this week" in low:f.update(from_date=(today-timedelta(days=today.weekday())).isoformat(),to_date=today.isoformat())
    dates=re.findall(r"\b\d{4}-\d{2}-\d{2}\b",q)
    if dates:f.update(from_date=dates[0],to_date=dates[-1])
    for key,pattern in {
        "serial":r'\bserial(?:\s+(?:no\.?|number))?\s*[:#]?\s*(?:"([^"]+)"|([A-Za-z0-9_.-]+))',
        "model":r'\bmodel(?:\s+(?:no\.?|number))?\s*[:#]?\s*(?:"([^"]+)"|([A-Za-z0-9_.-]+))',
        "shift":r'\bshift\s*[:#]?\s*(?:"([^"]+)"|([A-Za-z0-9_.-]+))',
        "operator":r'\boperator\s*[:#]?\s*(?:"([^"]+)"|([A-Za-z0-9_.-]+))',
    }.items():
        m=re.search(pattern,q,re.I)
        if m:
            v=m.group(1) or m.group(2)
            if v.lower() not in ("wise","all","summary","report","reports","performance","comparison","today","yesterday"):f[key]=v
    if re.search(r"\b(not[ -]?ok|nok|failed|failures|rejected)\b",low):f["result"]="NOT OK"
    elif re.search(r"\b(ok|passed|pass)\b",low):f["result"]="OK"
    elif "incomplete" in low:f["result"]="Incomplete"
    for group in ("date","shift","model","operator"):
        if re.search(r"\b"+group+r"[- ]wise\b|\bby "+group+r"\b",low):
            f["group_by"]=group
            if f.get(group,"").lower().lstrip("-")=="wise":f.pop(group,None)
            mode="summary"
    m=re.search(r"\brepeat(?:\s+number)?\s+(\d+)\b",low)
    if m:f["repeat_no"]=int(m.group(1))
    for side in ("lh","rh"):
        for kind in ("position","load"):
            if re.search(r"\b"+side+r"\b",low) and kind in low:f["metric"]=side+"_press_"+kind
    if re.search(r"\b(spc|control chart|capability|cpk)\b",low):mode="spc"
    if mode not in ("reports","summary","spc"):raise ValueError("Invalid report mode")
    if not f and not actions and not reuse and not re.search(r"\b(report|reports|summary|production|all|spc|trend|statistics)\b",low):
        raise ValueError("Try a serial, model, date, shift, result or summary request")
    return {"mode":mode,"filters":filters(f),"actions":actions,"reuse":reuse}

def query(repo,raw):
    f=filters(raw)
    # DB performs date and identifier selection before loading report snapshots.
    rows=repo.report_history(f)
    out=[]
    for row in rows:
        d=repo.detail(row["id"])
        if d:
            item=inspection(d)
            if not f.get("result") or item["overall_result"]==f["result"]:out.append(item)
    return out

def counts(rows):
    c=Counter(r["overall_result"] for r in rows);ok=c["OK"];bad=c["NOT OK"]
    return {"total":len(rows),"ok":ok,"nok":bad,"unknown":c["Not available"],"incomplete":c["Incomplete"],
            "pass_rate":100*ok/(ok+bad) if ok+bad else None}

def spc(rows,metric,lsl=None,usl=None):
    points=[{"serial":r["serial"],"started":r["started"],"value":r[metric]} for r in sorted(rows,key=lambda x:x["started"] or "") if r[metric] is not None and r["ended"]]
    values=[p["value"] for p in points];n=len(values)
    mean=statistics.mean(values) if n else None
    sd=statistics.stdev(values) if n>=2 else None
    mr=statistics.mean(abs(b-a) for a,b in zip(values,values[1:])) if n>=2 else None
    sigma=mr/1.128 if mr is not None else None
    ucl=mean+3*sigma if n>=2 else None;lcl=mean-3*sigma if n>=2 else None
    cp=(usl-lsl)/(6*sigma) if sigma and lsl is not None and usl is not None else None
    cpk=min(usl-mean,mean-lsl)/(3*sigma) if cp is not None else None
    return {"metric":metric,"label":METRICS[metric][0],"unit":METRICS[metric][1],"n":n,"mean":mean,"min":min(values) if n else None,"max":max(values) if n else None,"sd":sd,
            "ucl":ucl,"lcl":lcl,"lsl":lsl,"usl":usl,"cp":cp,"cpk":cpk,"points":points,"provisional":True,
            "out_of_control":sum(p["value"]>ucl or p["value"]<lcl for p in points) if ucl is not None else None}
def summary(rows,raw):
    f=filters(raw);group=f.get("group_by","date");groups=defaultdict(list)
    for r in rows:groups[(r["started"] or "")[:10] if group=="date" else r.get(group) or "Unassigned"].append(r)
    stats={k:spc(rows,k,f.get("lsl") if f.get("metric")==k else None,f.get("usl") if f.get("metric")==k else None) for k in METRICS}
    cycles=[r["cycle_seconds"] for r in rows if r["cycle_seconds"] is not None]
    repeats=Counter(r["serial"] for r in rows)
    return {"counts":counts(rows),"group_by":group,"groups":[{"label":k,**counts(v)} for k,v in sorted(groups.items())],"measurements":stats,
            "side_results":{side:dict(Counter(r[side+"_result"] for r in rows)) for side in ("lh","rh")},
            "cycle_seconds":{"min":min(cycles) if cycles else None,"max":max(cycles) if cycles else None,"mean":statistics.mean(cycles) if cycles else None},
            "repeated_serials":sum(n>1 for n in repeats.values())}


def demo_rows(raw):
    """Deterministic synthetic records, never stored in the production database."""
    f=filters(raw);today=datetime.now(IST).date();rows=[]
    for i in range(90):
        day=today-timedelta(days=i//15)
        started=datetime.combine(day,datetime.min.time(),IST)+timedelta(hours=6+(i%3)*8,minutes=(i%15)*3)
        ended=started+timedelta(seconds=25+i%8)
        lh="NOT OK" if i%17==0 else "OK";rh="NOT OK" if i%23==0 else "OK"
        r={"id":"demo-"+str(i),"serial":f"DEMO-{i+1:04}","model":f"DEMO-MODEL-{i%3+1}","part":"DEMO-PART","operator":f"Demo operator {i%3+1}","shift":"ABC"[i%3],"repeat_no":0,
           "started":started.isoformat(),"ended":ended.isoformat(),"cycle_seconds":(ended-started).total_seconds(),"lh_result":lh,"rh_result":rh,"overall_result":"OK" if lh==rh=="OK" else "NOT OK",
           "lh_press_position":round(125.4+.15*math.sin(i*1.7)+(.65 if i%17==0 else 0),3),
           "rh_press_position":round(125.3+.13*math.cos(i*1.2),3),
           "lh_press_load":round(12450+200*math.sin(i*.8)+(750 if i%17==0 else 0),2),
           "rh_press_load":round(12380+180*math.cos(i*1.1)+(600 if i%23==0 else 0),2)}
        ds=started.date().isoformat()
        if ds<f.get("from_date","") or ds>f.get("to_date","9999-12-31"):continue
        if any(str(r.get("overall_result" if k=="result" else k)).casefold()!=str(f[k]).casefold() for k in ("serial","model","shift","operator","result","repeat_no") if k in f):continue
        rows.append(r)
    return sorted(rows,key=lambda r:r["started"],reverse=True)
