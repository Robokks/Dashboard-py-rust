"""Offline report search, statistics and SPC. No model server or generated SQL."""
from datetime import datetime,date,timedelta,timezone
from collections import Counter,defaultdict
import re
import math
import statistics
from ..configuration.shifts import IST
from ..plc.report_bindings import report_binding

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
    "lh_position_result":("lh_position_result","lh_pressing_distance_result","lh_press_distance_result","lh_distance_result"),
    "rh_position_result":("rh_position_result","rh_pressing_distance_result","rh_press_distance_result","rh_distance_result"),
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
    # Physical PLC report convention: 0=Not tested, 1=OK, 2=NOT OK.
    if type(v) in (bool,int,float) and v in (0,1,2):return {0:"Not tested",1:"OK",2:"NOT OK"}[v]
    if isinstance(v,str):
        s=norm(v)
        if s in ("ok","pass","passed"):return "OK"
        if s in ("not_ok","nok","fail","failed"):return "NOT OK"
        if s in ("not_tested","untested"):return "Not tested"
    return "Not available"
def capture(data,mapping):
    out={}
    for r in mapping.get("rows",[]):
        if r.get("sheet")!="Report" or r["name"] not in data:continue
        source=r.get("source") or r["name"]
        if not r.get("source") or norm(source)==norm(r["name"]):
            if norm(source) not in ("lh_press_position_result","rh_press_position_result","lh_press_load_result","rh_press_load_result"):
                source=report_binding(r["name"]) or source
        out[source]=data[r["name"]]
    return out

def combined_result(pressing,position):
    if "NOT OK" in (pressing,position):return "NOT OK"
    if "Not tested" in (pressing,position):return "Not tested"
    if pressing==position=="OK":return "OK"
    return "Not available"
def inspection(detail):
    g=detail["general"];start=timestamp(g.get("started"));end=timestamp(g.get("ended"))
    rows=detail.get("report",[]);last=rows[-1] if rows else {}
    values={norm(k):v for k,v in (last.get("report_sources") or last.get("report_data") or {}).items()}
    # Accept legacy raw spreadsheet names only as a fallback to explicit bindings.
    known=dict(values)
    for k,v in values.items():
        if k in ("lh_press_position_result","rh_press_position_result","lh_press_load_result","rh_press_load_result"):continue
        canonical=report_binding(k)
        if canonical:known.setdefault(canonical,v)
    def get(k):
        return next((known[a] for a in ALIASES[k] if a in known),None)
    def has(k):return any(a in known for a in ALIASES[k])
    out={k:number(get(k)) for k in METRICS}
    out.update({k:result(get(k)) for k in ("lh_result","rh_result","overall_result")})
    # Older reports with no distance result retain their original side result.
    # For the nine-tag format, a missing/invalid position result cannot imply OK.
    separate=has("lh_position_result") or has("rh_position_result")
    if separate:
        for side in ("lh","rh"):
            out[side+"_result"]=combined_result(result(get(side+"_result")),result(get(side+"_position_result")))
    # Use only values and limit/result evidence saved with this test. Never
    # infer a parameter-specific failure from an overall or side result.
    out["parameter_evidence"]={}
    for key in METRICS:
        aliases=ALIASES[key]
        def recorded(suffixes):
            return next((values[a+"_"+suffix] for a in aliases for suffix in suffixes if a+"_"+suffix in values),None)
        feedback=result(recorded(("result","ok_nok","status")))
        if separate and feedback=="Not available":
            side=key[:2]
            feedback=result(get(side+"_position_result" if key.endswith("_position") else side+"_result"))
        lower=number(recorded(("lsl","lower_limit","min_limit")))
        upper=number(recorded(("usl","upper_limit","max_limit")))
        if lower is not None and upper is not None and lower>upper:lower=upper=None
        actual=out[key]
        outside=(actual is not None and ((lower is not None and actual<lower) or (upper is not None and actual>upper)))
        out["parameter_evidence"][key]={"feedback":feedback,"lower":lower,"upper":upper,"outside":outside}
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
    allowed={"from_date","to_date","serial","model","shift","operator","result","group_by","repeat_no","metric","lsl","usl","date_shift_pairs","measure_groups","analysis","failure_metric"}
    if any(k not in allowed and not list_filter(k) and k!="presentation" for k in raw):raise ValueError("Unknown report filter")
    out={}
    for k,v in raw.items():
        if v is None or v=="":continue
        if k=="date_shift_pairs":
            if not isinstance(v,list) or not 1<=len(v)<=50:raise ValueError("Invalid date/shift pairs")
            for p in v:
                if not isinstance(p,dict) or set(p)!={"date","shift"} or not isinstance(p["date"],str) or not isinstance(p["shift"],str) or not p["shift"].strip() or len(p["shift"])>32:raise ValueError("Invalid date/shift pair")
            v=[{"date":date.fromisoformat(p["date"]).isoformat(),"shift":p["shift"].strip().upper()} for p in v]
        elif k=="measure_groups":
            if not isinstance(v,list) or not 1<=len(v)<=8 or any(not isinstance(g,list) or not 1<=len(g)<=20 for g in v):raise ValueError("Invalid measurement conditions")
            for g in v:
                for c in g:
                    if not isinstance(c,dict) or set(c)!={"field","op","value"} or not isinstance(c["field"],str) or c["field"] not in (*METRICS,"cycle_seconds") or c["op"] not in ("gt","ge","lt","le","eq","ne") or number(c["value"]) is None:raise ValueError("Invalid measurement condition")
        elif list_filter(k):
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
        if k in ("metric","failure_metric") and v not in METRICS:raise ValueError("Invalid measurement")
        if k=="analysis" and v not in ("failure","pass_trend"):raise ValueError("Invalid analysis")
        if k=="presentation" and v not in ("graph","table","both"):raise ValueError("Invalid presentation")
        out[k]=v
    if out.get("from_date","")>out.get("to_date","9999-12-31") or out.get("to_date")=="9999-12-31":raise ValueError("Invalid date range")
    if "lsl" in out and "usl" in out and out["lsl"]>=out["usl"]:raise ValueError("LSL must be below USL")
    return out

DATE_TOKEN=r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[-/]\d{1,2}[-/]\d{4}|\d{1,2}[- ](?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)[- ]\d{4}|(?:the\s+)?day\s+before\s+yesterday|today|yesterday|tomorrow)\b"
def parse_date(token,today):
    low=" ".join(token.casefold().split())
    if low in ("day before yesterday","the day before yesterday"):return today-timedelta(days=2)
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

MEAS=r"\b(?P<field>cycle\s*time|test\s+duration|duration|(?:lh|rh|left|right)(?:\s+side)?\s+(?:(?:actual|bearing|press)\s+)*(?:position|distance|travel|load|force))\b"
NUM=r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)"
UNIT=r"(?:kN|N|mm|cm|milliseconds?|ms|seconds?|secs?|s|minutes?|mins?|min|hours?|hrs?|h|m)\b"
OPS={"greater than or equal to":"ge","less than or equal to":"le","at least":"ge","at most":"le","greater than":"gt","less than":"lt","more than":"gt","not equal to":"ne","equal to":"eq","above":"gt","below":"lt","over":"gt","under":"lt",">=":"ge","<=":"le","!=":"ne","==":"eq",">":"gt","<":"lt","=":"eq"}
COMPARE="(?:"+"|".join(re.escape(x).replace(r"\ ",r"\s+") for x in OPS)+")"
def measurement_field(label):
    label=label.lower()
    if "cycle" in label or "duration" in label:return "cycle_seconds"
    return ("lh" if label.startswith(("lh","left")) else "rh")+"_press_"+("load" if label.endswith(("load","force")) else "position")
def measurement_value(field,value,unit):
    unit=(unit or "").lower()
    scales=({"":1,"s":1,"sec":1,"secs":1,"second":1,"seconds":1,"ms":.001,"millisecond":.001,"milliseconds":.001,"min":60,"mins":60,"minute":60,"minutes":60,"h":3600,"hr":3600,"hrs":3600,"hour":3600,"hours":3600} if field=="cycle_seconds" else {"":1,"n":1,"kn":1000} if field.endswith("_load") else {"":1,"mm":1,"cm":10,"m":1000})
    if unit not in scales:raise ValueError("Unit does not match "+field)
    return float(value)*scales[unit]
def extract_measurements(q):
    pattern=re.compile(MEAS+r"\s*(?:is\s+|was\s+)?(?:(?:between|from)\s+(?P<lo>"+NUM+r")\s*(?P<lu>"+UNIT+r")?\s+(?:and|to)\s+(?P<hi>"+NUM+r")\s*(?P<hu>"+UNIT+r")?|(?P<op>"+COMPARE+r")\s*(?P<val>"+NUM+r")\s*(?P<unit>"+UNIT+r")?)",re.I)
    masked=re.sub(r'"[^"]*"',lambda m:" "*len(m.group()),q)
    matches=list(pattern.finditer(masked));groups=[];spans=[]
    for j,m in enumerate(matches):
        field=measurement_field(m.group("field"))
        if re.search(r"\b(?:exclude|excluding|except|without)\s*$",masked[:m.start()],re.I):raise ValueError("Use the opposite numeric comparison instead of exclude")
        if re.match(r"\s*(?:kgf?|lbf|lbs?|psi|bar|inch(?:es)?)\b",masked[m.end():],re.I):raise ValueError("Unsupported measurement unit")
        if m.group("lo") is not None:
            lo=measurement_value(field,m.group("lo"),m.group("lu") or m.group("hu"));hi=measurement_value(field,m.group("hi"),m.group("hu") or m.group("lu"))
            if lo>hi:raise ValueError("Measurement range start exceeds end")
            terms=[{"field":field,"op":"ge","value":lo},{"field":field,"op":"le","value":hi}]
        else:terms=[{"field":field,"op":OPS[" ".join(m.group("op").lower().split())],"value":measurement_value(field,m.group("val"),m.group("unit"))}]
        if not j:groups.append(terms)
        else:
            gap=masked[matches[j-1].end():m.start()]
            if re.fullmatch(r"\s*or\s*",gap,re.I):
                groups.append(terms);spans.append((matches[j-1].end(),m.start()))
            elif re.search(r"\bor\b",gap,re.I):raise ValueError("Ambiguous OR: put measurement alternatives next to each other")
            else:groups[-1].extend(terms)
        spans.append(m.span())
    rest=list(q)
    for a,z in spans:rest[a:z]=" "*(z-a)
    rest="".join(rest)
    if re.search(r"\b(?:position|distance|travel|load|force|cycle\s*time|duration)\s*(?:is\s+|was\s+)?(?:between\b|from\b|"+COMPARE+r")",re.sub(r'"[^"]*"',"",rest),re.I):raise ValueError("Specify LH/RH and a valid numeric comparison")
    return rest,groups

def interpret(query,previous=None,today=None):
    if not isinstance(query,str) or not query.strip() or len(query)>500:raise ValueError("Enter a report request (maximum 500 characters)")
    q=query.strip().replace("’","'").replace("–","-").replace("—","-")
    # Normalize the natural reverse spelling ("B shift", "A and B shifts").
    # Quoted identifiers remain literal.
    chunks=re.split(r'("[^"]*")',q)
    for i in range(0,len(chunks),2):
        chunks[i]=re.sub(r"\b([ABC](?:\s*(?:,|and\b|or\b|/|&)\s*[ABC])*)\s+shifts?\b",r"shift \1",chunks[i],flags=re.I)
    q="".join(chunks)
    # Correct known command-word typos only in analysis phrases, never
    # inside quoted values or arbitrary serial/model identifiers.
    chunks=re.split(r'("[^"]*")',q)
    for i in range(0,len(chunks),2):
        chunks[i]=re.sub(r"\b(?:failture|failtures|faliure|failuer|failue|faliures)\b(?=\s+(?:trends?|reports?|analysis|graphs?|charts?|rate|breakdown)\b)","failure",chunks[i],flags=re.I)
    q="".join(chunks)
    q=re.sub(r'\boperator\s+name\s*[:=]?\s*(?!")([A-Za-z0-9][A-Za-z0-9 ._\x27-]*?)(?=\s+(?:and\s+(?:export|shift|model|serial|(?:lh|rh|left|right)\s|cycle\s)|export|download|print|include|exclude|model\s|serial\s|shift\s|summary\b|report\b|graph\b|table\b|today\b|yesterday\b|tomorrow\b|(?:lh|rh|left|right)\s|cycle\s)|$)',lambda m:'operator "'+m.group(1).strip()+'"',q,flags=re.I)
    q=re.sub(r'\boperator\s+name\s+(?=")',"operator ",q,flags=re.I)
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
    failure_request=bool(re.search(r"\b(?:(?:failure|rejection)\s+reports?|(?:failure|rejection|failed|not[ -]?ok|nok)\s+(?:analysis|trends?|graphs?|charts?|breakdown|parameters?|reasons?|causes?))\b|\b(?:which|what)\s+(?:\w+\s+){0,3}parameters?\s+(?:has\s+|have\s+)?(?:failed|fail)\b|\b(?:parameter|reason|cause)[- ]wise\s+(?:failure|rejection|failed|not[ -]?ok|nok)\b|\b(?:lh|rh|left|right)\b.{0,45}\b(?:position|distance|load|force)\s+(?:failed|failures?|not[ -]?ok|nok)\b",low))
    if failure_request:
        if previous and not re.search(DATE_TOKEN,low,re.I) and not re.search(r"\b(?:last|past|previous|this)\s+(?:\d+\s+days?|week|month)\b|\b(?:shift|serial|model|operator|include|exclude|excluding|between|all)\b",low):
            original=prior_filters;f=dict(original);reuse=True
        f.pop("failure_metric",None)
        f["analysis"]="failure"
        mode="summary"
        named=list(dict.fromkeys(measurement_field(m.group("field")) for m in re.finditer(MEAS,low,re.I)))
        if len(named)==1 and named[0] in METRICS:f["failure_metric"]=named[0]
        # A failure analysis normally retains the population so that the trend
        # includes passing measurements. An explicit NOT OK filter still works.
    pass_pattern=r"\b(?:pass(?:ed|ing)?|ok|yield)\s+(?:rate\s+)?(?:trends?|graphs?|charts?)\b|\btrend\s+(?:of|for)\s+(?:pass(?:ed)?|ok|yield)\b"
    pass_trend=bool(re.search(pass_pattern,low)) and not failure_request
    if pass_trend:
        f["analysis"]="pass_trend";f.pop("failure_metric",None);mode="summary"
    is_graph=bool(re.search(r"\b(graphs?|charts?|plot)\b",low))
    is_table=bool(re.search(r"\b(tables?|tabular)\b",low))
    if is_graph or is_table:
        f["presentation"]="both" if is_graph and is_table else "graph" if is_graph else "table"
        if mode=="reports":mode="summary"
    if (failure_request or pass_trend) and not re.search(r"\b(?:graph|chart|table)\s+only\b|\bonly\s+(?:graphs?|charts?|tables?)\b",low):f["presentation"]="both"
    if explicit_summary or (mode!="spc" and re.search(r"\b(production|statistics|average|compare|trend|rejection rate)\b",low)):mode="summary"
    measurement_text,groups=extract_measurements(q)
    if groups:f["measure_groups"]=groups
    pieces=re.split(r'\b(include|including|exclude|excluding|except|without)\b(?=(?:[^"]*"[^"]*")*[^"]*$)',measurement_text,flags=re.I)
    base=pieces[0]
    clauses=[("base",base)]+[("exclude" if pieces[i].lower() in ("exclude","excluding","except","without") else "include",pieces[i+1]) for i in range(1,len(pieces),2)]
    date_text=re.sub(r'"[^"]+"',"",base)
    pair_pattern=re.compile("("+DATE_TOKEN+r")\s*(?:'s\s*)?(?:shift\s*[:#]?\s*)?([ABC])\b(?!\s*(?:,|/|&|\band\b|\bor\b)\s*[ABC]\b)",re.I)
    pairs=list(pair_pattern.finditer(date_text));all_dates=list(re.finditer(DATE_TOKEN,date_text,re.I))
    if len(pairs)>=2 and len(pairs)==len(all_dates) and not re.search(r"\bbetween\b",date_text,re.I):
        f["date_shift_pairs"]=[{"date":parse_date(m.group(1),today).isoformat(),"shift":m.group(2).upper()} for m in pairs]
        days=[p["date"] for p in f["date_shift_pairs"]];f.update(from_date=min(days),to_date=max(days))
        f.pop("shift",None);f.pop("include_shift",None);f.pop("include_date",None)
        parts=re.split(r'("[^"]*")',base)
        for i in range(0,len(parts),2):parts[i]=pair_pattern.sub(" ",parts[i])
        clauses[0]=("base","".join(parts));date_text=""
    elif len(pairs)==1 and len(all_dates)==1 and "shift" not in pairs[0].group().lower():
        f["shift"]=pairs[0].group(2).upper()
    date_matches=list(re.finditer(DATE_TOKEN,date_text,re.I))
    found=[parse_date(m.group(),today).isoformat() for m in date_matches]
    relative=re.search(r"\b(?:last|past|previous)\s+(\d+)\s+days?\b",date_text,re.I)
    if relative:
        days=int(relative.group(1))
        if not 1<=days<=3660 or found:raise ValueError("Choose one valid relative date range")
        f.update(from_date=(today-timedelta(days=days-1)).isoformat(),to_date=today.isoformat())
    if re.search(r"\bbetween\b",date_text,re.I) and len(found)!=2:raise ValueError("Between requires two dates")
    if found:
        if len(found)>2:raise ValueError("Use one date or a between/from-to date range, or include dates explicitly")
        if len(found)==2 and re.search(r"\bor\b",date_text[date_matches[0].end():date_matches[1].start()],re.I) and not re.search(r"\bbetween\b",date_text,re.I):
            f.pop("from_date",None);f.pop("to_date",None);merge_list(f,"include_date",found)
        else:
            f.update(from_date=min(found),to_date=max(found))
    elif relative:pass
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
        result_text=re.sub(r"\b(?:failed|failures|rejected)\b","",clause,flags=re.I) if failure_request and polarity=="base" else clause
        if pass_trend and polarity=="base":result_text=re.sub(pass_pattern,"",result_text,flags=re.I)
        rs=result_tokens(result_text)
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
    elif failure_request or pass_trend or f.get("analysis") in ("failure","pass_trend"):mode="summary";f.pop("metric",None)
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
    if f.get("date_shift_pairs"):
        stamp=timestamp(row.get("started"))
        if not stamp or not any(p["date"]==stamp.date().isoformat() and p["shift"].casefold()==str(row.get("shift") or "").casefold() for p in f["date_shift_pairs"]):return False
    if not master and f.get("measure_groups"):
        def test(c):
            v=number(row.get(c["field"]));t=c["value"]
            if v is None:return False
            return {"gt":v>t,"ge":v>=t,"lt":v<t,"le":v<=t,"eq":math.isclose(v,t,rel_tol=0,abs_tol=1e-9),"ne":not math.isclose(v,t,rel_tol=0,abs_tol=1e-9)}[c["op"]]
        if not any(all(test(c) for c in g) for g in f["measure_groups"]):return False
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

CHOICE_FIELDS=("model","serial","shift","operator","repeat_no")

def query_with_choices(repo,raw):
    """Cascading master-data choices, independent of each field's own value.

    Date and advanced master constraints always apply. Choices use master
    records rather than loading every report payload a second time. Result
    and measurement filters still apply to the actual matching reports.
    """
    f=filters(raw)
    rows=query(repo,f)
    # Query each field's alternatives with its own value removed. This keeps
    # an empty/mistyped selection recoverable without broadening actual results.
    choices={}
    limited=[]
    for key in CHOICE_FIELDS:
        scope={k:v for k,v in f.items() if k!=key}
        try:
            candidates=repo.report_history(scope)
        except ValueError as exc:
            if "More than 10000" not in str(exc):raise
            # An overlarge population is not a complete list.
            candidates=rows;limited.append(key)
        values={r[key] for r in candidates if matches_lists(r,scope,master=True) and r.get(key) is not None and str(r[key]).strip()}
        choices[key]=sorted(values,key=(lambda v:v) if key=="repeat_no" else (lambda v:(str(v).casefold(),str(v))))
    return {"rows":rows,"summary":summary(rows,f),"choices":choices,"limited_choices":limited}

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
def failure_analysis(rows,metric=None):
    keys=[metric] if metric else list(METRICS)
    parameters=[];events=[];unidentified=[]
    ordered=sorted(rows,key=lambda r:(r.get("started") or "",r.get("id") or ""))
    for key in keys:
        label,unit=METRICS[key];points=[];confirmed=outside=assessed=0;daily=defaultdict(lambda:{"confirmed":0,"outside":0})
        for r in ordered:
            if not r.get("ended") or r.get("overall_result") in ("Not tested","Incomplete"):continue
            ev=r.get("parameter_evidence",{}).get(key,{})
            feedback=ev.get("feedback","Not available");actual=number(r.get(key));out=bool(ev.get("outside"))
            has_limit=actual is not None and (ev.get("lower") is not None or ev.get("upper") is not None)
            if feedback in ("OK","NOT OK") or has_limit:assessed+=1
            day=(r.get("started") or "")[:10] or "Unknown"
            daily[day]
            if feedback=="NOT OK":confirmed+=1;daily[day]["confirmed"]+=1
            if out:outside+=1;daily[day]["outside"]+=1
            if actual is not None:points.append({"serial":r.get("serial"),"id":r.get("id"),"started":r.get("started"),"value":actual,"feedback":feedback,"outside":out,"lower":ev.get("lower"),"upper":ev.get("upper")})
            if feedback=="NOT OK" or out:events.append({"id":r.get("id"),"serial":r.get("serial"),"started":r.get("started"),"shift":r.get("shift"),"parameter":label,"value":actual,"unit":unit,"lower":ev.get("lower"),"upper":ev.get("upper"),"feedback":feedback,"outside":out,"limit_result":"NOT OK" if out else "OK" if has_limit and ev.get("lower") is not None and ev.get("upper") is not None else "Not available","evidence_note":"Recorded OK conflicts with recorded limits" if out and feedback=="OK" else "Outside recorded limits" if out else "Parameter NOT OK","overall":r.get("overall_result")})
        parameters.append({"key":key,"label":label,"unit":unit,"confirmed":confirmed,"outside":outside,"assessed":assessed,"recorded":len(points),"points":points,"daily":[{"date":d,**v} for d,v in sorted(daily.items())]})
    for r in ordered:
        if r.get("overall_result")!="NOT OK":continue
        ev=r.get("parameter_evidence",{})
        if not any(v.get("feedback")=="NOT OK" or v.get("outside") for v in ev.values()):
            sides=[side.upper() for side in ("lh","rh") if r.get(side+"_result")=="NOT OK"]
            unidentified.append({"id":r.get("id"),"serial":r.get("serial"),"started":r.get("started"),"shift":r.get("shift"),"side":", ".join(sides) or "Not available","reason":"Parameter cause not recorded"})
    return {"parameters":parameters,"events":events,"unidentified":unidentified,"overall_nok":sum(r.get("overall_result")=="NOT OK" for r in rows),
            "note":"Counts are parameter events, not unique failed tests. The recorded result is the original test result. Limit result is independently calculated from recorded limits. A Recorded OK outside limits is a mismatch, not a confirmed pass. Trend uses recorded final measurements, not within-cycle samples."}

def quality_trend(rows,f):
    # Count the full selected population, not merely passed/failed rows.
    # Group by the recorded test-start timestamp in IST.
    stamps=[(r,timestamp(r.get("started"))) for r in rows]
    stamps=[(r,t) for r,t in stamps if t is not None]
    days={t.date().isoformat() for _,t in stamps}
    single=bool(f.get("from_date") and f.get("from_date")==f.get("to_date")) or (not f.get("from_date") and not f.get("to_date") and len(days)==1)
    buckets=defaultdict(list)
    for r,t in stamps:buckets[t.strftime("%Y-%m-%d %H:00" if single else "%Y-%m-%d")].append(r)
    if single:
        day=f.get("from_date") or next(iter(days),None)
        if day:
            for h in range(24):buckets[f"{day} {h:02}:00"]
    elif f.get("from_date") and f.get("to_date"):
        start=date.fromisoformat(f["from_date"]);end=date.fromisoformat(f["to_date"])
        if (end-start).days<=3660:
            for i in range((end-start).days+1):buckets[(start+timedelta(days=i)).isoformat()]
    groups=[]
    for k,v in sorted(buckets.items()):
        c=counts(v);known=c["ok"]+c["nok"]
        groups.append({"label":k,**c,"failure_rate":100*c["nok"]/known if known else None})
    outcome="nok" if f.get("analysis")=="failure" else "ok"
    return {"interval":"hour" if single else "day","outcome":outcome,"groups":groups,
            "note":"Test start time (IST). Rate = selected outcome / (OK + NOT OK). Empty or unclassified-only intervals have no rate. Unknown, incomplete and not tested are reported separately. Report selection filters apply."}

def summary(rows,raw):
    f=filters(raw);group=f.get("group_by","date");groups=defaultdict(list)
    for r in rows:groups[(r["started"] or "")[:10] if group=="date" else r.get(group) or "Unassigned"].append(r)
    stats={k:spc(rows,k,f.get("lsl") if f.get("metric")==k else None,f.get("usl") if f.get("metric")==k else None) for k in METRICS}
    cycles=[r["cycle_seconds"] for r in rows if r["cycle_seconds"] is not None]
    repeats=Counter(r["serial"] for r in rows)
    return {"counts":counts(rows),"group_by":group,"groups":[{"label":k,**counts(v)} for k,v in sorted(groups.items())],"measurements":stats,
            "side_results":{side:dict(Counter(r[side+"_result"] for r in rows)) for side in ("lh","rh")},
            "cycle_seconds":{"min":min(cycles) if cycles else None,"max":max(cycles) if cycles else None,"mean":statistics.mean(cycles) if cycles else None},
            "repeated_serials":sum(n>1 for n in repeats.values()),"failure":failure_analysis(rows,f.get("failure_metric")) if f.get("analysis")=="failure" else None,"quality_trend":quality_trend(rows,f) if f.get("analysis") in ("failure","pass_trend") else None}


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
        uid="demo-"+str(i);serial=f"DEMO-{i+1:04}"
        a=started.astimezone(timezone.utc).isoformat();z=ended.astimezone(timezone.utc).isoformat()
        master.append((uid,"demo-request-"+str(i),serial,0,"DEMO-PART",model,f"Demo operator {i%3+1}",shift,a,z))
        values={
            "lh_press_position":round(125.4+.15*math.sin(i*1.7)+(.65 if i%17==0 else 0),3),
            "rh_press_position":round(125.3+.13*math.cos(i*1.2),3),
            "lh_press_load":round(12450+200*math.sin(i*.8)+(750 if i%17==0 else 0),2),
            "rh_press_load":round(12380+180*math.cos(i*1.1)+(600 if i%23==0 else 0),2)}
        # Explicit synthetic parameter feedback and capture-time limits.
        for key in METRICS:
            values[key+"_lsl"]=124.8 if key.endswith("_position") else 12000
            values[key+"_usl"]=126.0 if key.endswith("_position") else 13000
            values[key+"_result"]="OK" if values[key+"_lsl"]<=values[key]<=values[key+"_usl"] else "NOT OK"
        for side in ("lh","rh"):
            values[side+"_result"]="OK" if all(values[key+"_result"]=="OK" for key in METRICS if key.startswith(side+"_")) else "NOT OK"
        values["overall_result"]="OK" if values["lh_result"]==values["rh_result"]=="OK" else "NOT OK"
        if i%19!=0:reports.append(("demo-report-"+str(i),uid,z,json.dumps({"report_sources":values})))
    return tuple(master),tuple(reports)

def demo_rows(raw,*,with_choices=False):
    """Seed an isolated SQLite in-memory database, then use the real report query."""
    from ..storage.store import Store
    master,reports=demo_seed(datetime.now(IST).date())
    store=Store(":memory:")
    try:
        with store.db:
            store.db.executemany("INSERT INTO master VALUES(?,?,?,?,?,?,?,?,?,?)",master)
            store.db.executemany("INSERT INTO report VALUES(?,?,?,?)",reports)
        return query_with_choices(store,raw) if with_choices else query(store,raw)
    finally:store.close()
