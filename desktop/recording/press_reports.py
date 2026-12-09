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
    elif not rows:out["overall_result"]="Not tested"
    out["datalog_received"]=bool(rows)
    out["status_detail"]="Master log closed without final datalog; test not confirmed (possibly aborted)" if end and not rows else "Test not closed" if not end else "Final datalog recorded"
    out.update({k:g.get(k) for k in ("id","serial","model","part","operator","shift","repeat_no")})
    out.update(started=start.isoformat() if start else None,ended=end.isoformat() if end else None,
               cycle_seconds=(end-start).total_seconds() if rows and start and end and end>=start else None)
    return out
LIST_FIELDS=("serial","model","shift","operator","result","date")
RESULTS=("OK","NOT OK","Not available","Incomplete","Not tested")
def list_filter(k):
    return any(k==prefix+field for prefix in ("include_","exclude_") for field in LIST_FIELDS)

def filters(raw):
    if not isinstance(raw,dict):raise ValueError("Invalid filters")
    allowed={"from_date","to_date","serial","model","shift","operator","result","group_by","repeat_no","metric","lsl","usl"}
    if any(k not in allowed and not list_filter(k) and k!="presentation" for k in raw):raise ValueError("Unknown report filter")
    out={}
    for k,v in raw.items():
        if v is None or v=="":continue
        if list_filter(k):
            if not isinstance(v,list) or not 1<=len(v)<=50 or any(not isinstance(x,str) or not x.strip() or len(x)>100 for x in v):
                raise ValueError("Invalid include/exclude filter")
            v=list(dict.fromkeys(x.strip() for x in v))
            if k.endswith("_date"):v=[date.fromisoformat(x).isoformat() for x in v]
            if k.endswith("_result") and any(x not in RESULTS for x in v):raise ValueError("Invalid result")
        elif k in ("lsl","usl"):
            if number(v) is None:raise ValueError("Invalid specification limit")
        elif k=="repeat_no":
            if type(v) is not int or v<0:raise ValueError("Invalid repeat number")
        elif not isinstance(v,str) or len(v)>100:raise ValueError("Invalid report filter")
        if k in ("from_date","to_date"):v=date.fromisoformat(v).isoformat()
        if k=="result" and v not in RESULTS:raise ValueError("Invalid result")
        if k=="group_by" and v not in ("date","shift","model","operator"):raise ValueError("Invalid grouping")
        if k=="metric" and v not in METRICS:raise ValueError("Invalid measurement")
        if k=="presentation" and v not in ("graph","table","both"):raise ValueError("Invalid presentation")
        out[k]=v
    if out.get("from_date","")>out.get("to_date","9999-12-31") or out.get("to_date")=="9999-12-31":raise ValueError("Invalid date range")
    if "lsl" in out and "usl" in out and out["lsl"]>=out["usl"]:raise ValueError("LSL must be below USL")
    return out

DATE_TOKEN=r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[-/]\d{1,2}[-/]\d{4}|\d{1,2}[- ](?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)[- ]\d{4}|today|yesterday|tomorrow)\b"
def parse_date(token,today):
    low=token.casefold()
    if low in ("today","yesterday","tomorrow"):
        return today+timedelta(days={"today":0,"yesterday":-1,"tomorrow":1}[low])
    token=token.replace("/","-")
    for fmt in ("%Y-%m-%d","%d-%m-%Y","%d-%b-%Y","%d-%B-%Y","%d %b %Y","%d %B %Y"):
        try:return datetime.strptime(token,fmt).date()
        except ValueError:continue
    raise ValueError("Invalid date: "+token)

FIELD_PATTERN=r"\b(serial(?:\s+(?:no\.?|number))?s?|models?(?:\s+(?:no\.?|number))?|shifts?|operators?)\b"
IDENT=r'"([^"]+)"|([A-Za-z0-9_][A-Za-z0-9_.-]*)'
STOP=set("all wise summary report reports performance comparison today yesterday tomorrow and or to from between include including exclude excluding except not with by for on in of excel pdf print spc production result results model models serial serials shift shifts operator operators date dates group graph graphs chart charts table tables ok nok failed failures pass passed incomplete unknown view generate export download save create show display list find search get compare calculate select".split())
def identifiers(tail):
    out=[];rest=tail.lstrip(" :#=")
    while rest:
        m=re.match(IDENT,rest)
        if not m:break
        v=m.group(1) or m.group(2)
        if not m.group(1) and (v.casefold() in STOP or re.fullmatch(DATE_TOKEN,v,re.I)):break
        out.append(v);rest=rest[m.end():]
        sep=re.match(r"\s*(?:,\s*(?:and\s+|or\s+)?|\band\b|\bor\b|/|&)\s*",rest,re.I)
        if not sep:break
        rest=rest[sep.end():]
    return out

def merge_list(f,key,values):
    if values:f[key]=list(dict.fromkeys(f.get(key,[])+values))

def result_tokens(text):
    text=re.sub(r'"[^"]+"',"",text)
    text=re.sub(r"\b(?:pass|rejection|failure)\s+rate\b","",text,flags=re.I)
    matches=re.findall(r"\b(?:not[ -]?tested|untested|aborted|abort|no datalog|missing datalog|not[ -]?ok|nok|failed|failures|rejected|not available|unknown|incomplete|ok|passed|pass)\b",text,re.I)
    return list(dict.fromkeys("NOT OK" if norm(v) in ("not_ok","notok","nok","failed","failures","rejected") else "Not available" if norm(v) in ("unknown","not_available") else "Not tested" if norm(v) in ("not_tested","nottested","untested","aborted","abort","no_datalog","missing_datalog") else "Incomplete" if v.lower()=="incomplete" else "OK" for v in matches))

def interpret(query,previous=None,today=None):
    if not isinstance(query,str) or not query.strip() or len(query)>500:raise ValueError("Enter a report request (maximum 500 characters)")
    q=query.strip().replace("’","'").replace("–","-").replace("—","-")
    # Normalize the natural reverse spelling ("B shift", "A and B shifts").
    # Quoted identifiers remain literal.
    chunks=re.split(r'("[^"]*")',q)
    for i in range(0,len(chunks),2):
        chunks[i]=re.sub(r"\b([ABC](?:\s*(?:,|and\b|or\b|/|&)\s*[ABC])*)\s+shifts?\b",r"shift \1",chunks[i],flags=re.I)
    q="".join(chunks)
    # "All shifts" is an explicit wildcard, not an incomplete shift filter.
    all_shifts=bool(re.search(r"\b(?:all\s+shifts?|shifts?\s+all|every\s+shift)\b",re.sub(r'"[^"]*"',"",q),re.I))
    if all_shifts:
        chunks=re.split(r'("[^"]*")',q)
        for i in range(0,len(chunks),2):
            chunks[i]=re.sub(r"\b(?:all\s+shifts?|shifts?\s+all|every\s+shift)\b","all",chunks[i],flags=re.I)
        q="".join(chunks)
    low=re.sub(r'"[^"]+"',"",q).lower();today=today or datetime.now(IST).date()
    # Reject SQL-shaped commands rather than silently interpreting them as broad
    # report requests. This is UX validation, not the SQL injection boundary:
    # repositories still bind every value, including quoted literal identifiers.
    if re.search(r"(?i)(?:;|--|/\*|\*/|\bunion\s+select\b|\bor\s+'?\d+'?\s*=\s*'?\d+'?|\b(?:select|delete|drop|truncate|insert|update|alter|exec(?:ute)?)\s+(?:\*|from\b|table\b|database\b|into\b|set\b|master\b))",low):
        raise ValueError("Use report search commands, not SQL; quoted identifiers are treated as literal values")
    prior=previous or {}
    if not isinstance(prior,dict) or prior.get("mode","reports") not in ("reports","summary","spc"):raise ValueError("Invalid report context")
    reuse=bool(re.search(r"\b(same|current report|current summary|current spc|that report|this report|this summary|this spc)\b",low))
    # Page context is independent of filter reuse. Ordinary searches from the
    # summary or SPC page must not unexpectedly navigate to Individual Report.
    prior_filters=filters(prior.get("filters",{}))
    prior_mode=prior.get("mode","reports")
    original=prior_filters if reuse else {}
    f=dict(original);mode=prior_mode
    explicit_individual=bool(re.search(r"\b(individual|single|detail(?:ed)?|specific)\s+(?:test\s+)?report\b|\bopen\s+(?:the\s+)?individual\b",low))
    explicit_summary=bool(re.search(r"\b(summary|production summary)\b",low))
    explicit_spc=bool(re.search(r"\b(spc|control charts?|capability|cpk)\b",low))
    # Preserve context for an action-only or display-only follow-up.
    action_only=bool(re.fullmatch(r"(?:please\s+)?(?:export|download|save|print|generate|show|create|view)\s+(?:(?:the|as|to|in|a|an|and|or)\s+|(?:excel|xlsx|pdf|graphs?|charts?|tables?|print)\b[\s,]*)+\s*[.!]?",low))
    if action_only and previous:
        reuse=True;original=prior_filters;f=dict(original)
    actions=[action for pattern,action in ((r"\b(excel|xlsx)\b","xlsx"),(r"\bpdf\b","pdf"),(r"\bprint\b","print")) if re.search(pattern,low)]
    is_graph=bool(re.search(r"\b(graphs?|charts?|plot)\b",low))
    is_table=bool(re.search(r"\b(tables?|tabular)\b",low))
    if is_graph or is_table:
        f["presentation"]="both" if is_graph and is_table else "graph" if is_graph else "table"
        if mode=="reports":mode="summary"
    if explicit_summary or (mode!="spc" and re.search(r"\b(production|statistics|average|compare|trend|rejection rate)\b",low)):mode="summary"
    pieces=re.split(r"\b(include|including|exclude|excluding|except|without)\b",q,flags=re.I)
    base=pieces[0]
    clauses=[("base",base)]+[("exclude" if pieces[i].lower() in ("exclude","excluding","except","without") else "include",pieces[i+1]) for i in range(1,len(pieces),2)]
    date_text=re.sub(r'"[^"]+"',"",base)
    date_matches=list(re.finditer(DATE_TOKEN,date_text,re.I))
    found=[parse_date(m.group(),today).isoformat() for m in date_matches]
    if re.search(r"\bbetween\b",date_text,re.I) and len(found)!=2:raise ValueError("Between requires two dates")
    if found:
        if len(found)>2:raise ValueError("Use one date or a between/from-to date range, or include dates explicitly")
        if len(found)==2 and re.search(r"\bor\b",date_text[date_matches[0].end():date_matches[1].start()],re.I) and not re.search(r"\bbetween\b",date_text,re.I):
            f.pop("from_date",None);f.pop("to_date",None);merge_list(f,"include_date",found)
        else:
            f.update(from_date=min(found),to_date=max(found))
    elif re.search(r"\bbetween\b|\bfrom\s+\d",date_text,re.I):
        raise ValueError("Enter dates as YYYY-MM-DD or DD/MM/YYYY")
    elif "last month" in date_text.lower():
        end=today.replace(day=1)-timedelta(days=1);f.update(from_date=end.replace(day=1).isoformat(),to_date=end.isoformat())
    elif "this month" in date_text.lower():f.update(from_date=today.replace(day=1).isoformat(),to_date=today.isoformat())
    elif "last week" in date_text.lower():
        end=today-timedelta(days=today.weekday()+1);f.update(from_date=(end-timedelta(days=6)).isoformat(),to_date=end.isoformat())
    elif "this week" in date_text.lower():f.update(from_date=(today-timedelta(days=today.weekday())).isoformat(),to_date=today.isoformat())
    for polarity,clause in clauses:
        consumed=False
        field_text=re.sub(r'"[^"]+"',lambda m:" "*len(m.group()),clause)
        # Ignore field names inside IDs such as DEMO-MODEL-2, but preserve
        # the original clause offsets for reading values.
        field_text=re.sub(r"[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)+",lambda m:" "*len(m.group()),field_text)
        for m in re.finditer(FIELD_PATTERN,field_text,re.I):
            key=next(k for k in ("serial","model","shift","operator") if m.group().lower().startswith(k))
            tail=clause[m.end():]
            if re.match(r"[- ]wise\b",tail,re.I):continue
            vals=identifiers(tail)
            if not vals:
                if key=="shift" and re.match(r"\s+(?:all\b|wise\b|summary\b|reports?\b|comparison\b|performance\b|results?\b|production\b|based\b)",tail,re.I) is None and not re.search(r"\b(?:by|per|each)\s+$",field_text[:m.start()],re.I):
                    raise ValueError("Specify a shift, for example shift A or A shift")
                continue
            consumed=True
            if polarity=="base" and len(vals)==1 and key not in f:f[key]=vals[0]
            elif polarity=="exclude":merge_list(f,"exclude_"+key,vals)
            else:
                old=[f.pop(key)] if key in f else []
                merge_list(f,"include_"+key,old+vals)
        rs=result_tokens(clause)
        if rs:
            consumed=True
            if polarity=="base" and len(rs)==1:f["result"]=rs[0]
            elif polarity=="exclude":merge_list(f,"exclude_result",rs)
            else:
                old=[f.pop("result")] if "result" in f else []
                merge_list(f,"include_result",old+rs)
        if polarity!="base":
            ds=[parse_date(m.group(),today).isoformat() for m in re.finditer(DATE_TOKEN,re.sub(r'"[^"]+"',"",clause),re.I)]
            if ds:consumed=True;merge_list(f,polarity+"_date",ds)
            if not consumed:raise ValueError("Specify what to "+polarity+": shift, model, serial, operator, result or date")
    for group in ("date","shift","model","operator"):
        if re.search(r"\b"+group+r"[- ]wise\b|\bby "+group+r"\b",low):
            f["group_by"]=group;mode="summary"
    m=re.search(r"\brepeat(?:\s+number)?\s+(\d+)\b",low)
    if m:f["repeat_no"]=int(m.group(1))
    for side in ("lh","rh"):
        for kind in ("position","load"):
            if re.search(r"\b"+side+r"\b",low) and kind in low:f["metric"]=side+"_press_"+kind
    if explicit_individual:mode="reports"
    elif explicit_spc or (is_graph and "metric" in f):mode="spc"
    elif explicit_summary:mode="summary"
    if mode=="summary" and not explicit_spc and not explicit_individual:
        for k in ("group_by","presentation"):
            if k not in f and k in prior_filters and prior_mode=="summary":f[k]=prior_filters[k]
    elif mode=="spc" and prior_mode=="spc":
        for k in ("metric","presentation"):
            if k not in f and k in prior_filters:f[k]=prior_filters[k]
        if f.get("metric")==prior_filters.get("metric"):
            for k in ("lsl","usl"):
                if k not in f and k in prior_filters:f[k]=prior_filters[k]
    if all_shifts:
        for k in ("shift","include_shift","exclude_shift","date_shift_pairs"):f.pop(k,None)
    if mode not in ("reports","summary","spc"):raise ValueError("Invalid report mode")
    if not f and not actions and not reuse and not re.search(r"\b(report|reports|summary|production|all|spc|trend|statistics)\b",low):
        raise ValueError("Try a serial, model, date, shift, result or summary request")
    f=filters(f)
    return {"mode":mode,"filters":f,"actions":actions,"reuse":reuse and f==original and mode==prior.get("mode")}

def matches_lists(row,f,*,master=False):
    for field in LIST_FIELDS:
        if master and field=="result":continue
        if field=="date":
            stamp=timestamp(row.get("started"))
            val=stamp.date().isoformat() if stamp else ""
        else:val=row.get("overall_result" if field=="result" else field)
        v=str(val or "").casefold()
        inc=f.get("include_"+field)
        exc=f.get("exclude_"+field,[])
        if inc and v not in {x.casefold() for x in inc}:return False
        if v in {x.casefold() for x in exc}:return False
    return True

def query(repo,raw):
    f=filters(raw)
    # DB performs date and identifier selection before loading report snapshots.
    rows=repo.report_history(f)
    out=[]
    for row in rows:
        if not matches_lists(row,f,master=True):continue
        d=repo.detail(row["id"])
        if d:
            item=inspection(d)
            if (not f.get("result") or item["overall_result"]==f["result"]) and matches_lists(item,f):out.append(item)
    return out

def counts(rows):
    c=Counter(r["overall_result"] for r in rows);ok=c["OK"];bad=c["NOT OK"]
    return {"total":len(rows),"ok":ok,"nok":bad,"unknown":c["Not available"],"incomplete":c["Incomplete"],"not_tested":c["Not tested"],"tested":ok+bad+c["Not available"],
            "pass_rate":100*ok/(ok+bad) if ok+bad else None}

def spc(rows,metric,lsl=None,usl=None):
    points=[{"serial":r["serial"],"started":r["started"],"value":r[metric]} for r in sorted(rows,key=lambda x:x["started"] or "") if r[metric] is not None and r["ended"] and r["overall_result"] not in ("Not tested","Incomplete")]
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


# Generate once per calendar day per process. The SQLite database is private to
# the demo request, never attached to or persisted in a production database.
from functools import lru_cache
import json

@lru_cache(maxsize=2)
def demo_seed(today):
    now=datetime.now(IST);master=[];reports=[]
    for i in range(315):
        day=today-timedelta(days=i//15)
        j=i%15
        midnight=datetime.combine(day,datetime.min.time(),IST)
        if day==today:
            # Fill the elapsed portion of today, never produce future timestamps.
            elapsed=max(0,(now-midnight).total_seconds()-60)
            started=midnight+timedelta(seconds=elapsed*(j+1)/16)
        else:
            started=midnight+timedelta(hours=6+(j%3)*8,minutes=(j//3)*17)
        ended=min(started+timedelta(seconds=25+i%8),now) if day==today else started+timedelta(seconds=25+i%8)
        hour=started.hour;shift="A" if 6<=hour<14 else "B" if 14<=hour<22 else "C"
        model=f"DEMO-MODEL-{i%3+1}"
        lh="NOT OK" if i%17==0 else "OK";rh="NOT OK" if i%23==0 else "OK"
        uid="demo-"+str(i);serial=f"DEMO-{i+1:04}"
        a=started.astimezone(timezone.utc).isoformat();z=ended.astimezone(timezone.utc).isoformat()
        master.append((uid,"demo-request-"+str(i),serial,0,"DEMO-PART",model,f"Demo operator {i%3+1}",shift,a,z))
        values={"lh_result":lh,"rh_result":rh,"overall_result":"OK" if lh==rh=="OK" else "NOT OK",
            "lh_press_position":round(125.4+.15*math.sin(i*1.7)+(.65 if i%17==0 else 0),3),
            "rh_press_position":round(125.3+.13*math.cos(i*1.2),3),
            "lh_press_load":round(12450+200*math.sin(i*.8)+(750 if i%17==0 else 0),2),
            "rh_press_load":round(12380+180*math.cos(i*1.1)+(600 if i%23==0 else 0),2)}
        if i%19!=0:reports.append(("demo-report-"+str(i),uid,z,json.dumps({"report_sources":values})))
    return tuple(master),tuple(reports)

def demo_rows(raw):
    """Seed an isolated SQLite in-memory database, then use the real report query."""
    from ..storage.store import Store
    master,reports=demo_seed(datetime.now(IST).date())
    store=Store(":memory:")
    try:
        with store.db:
            store.db.executemany("INSERT INTO master VALUES(?,?,?,?,?,?,?,?,?,?)",master)
            store.db.executemany("INSERT INTO report VALUES(?,?,?,?)",reports)
        return query(store,raw)
    finally:store.close()
