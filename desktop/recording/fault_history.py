"""Read-only fault occurrence history, with IST date filtering and legacy fallback."""
import json
from datetime import date,datetime,time,timedelta,timezone
from desktop.configuration.shifts import IST

def observation_time():return datetime.now(timezone.utc).isoformat()

def date_bounds(first,last):
    a=date.fromisoformat(first) if first else None
    b=date.fromisoformat(last) if last else None
    if a and b and a>b:raise ValueError("From date must not exceed To date")
    try:
        return tuple(datetime.combine(d,time.min,IST).astimezone(timezone.utc).isoformat() if d else None
                     for d in (a,b+timedelta(days=1) if b else None))
    except OverflowError as e:raise ValueError("Date out of range") from e

def capture_context(snapshot,fid,catalog,test,actor,shift):
    test=test or {}
    general={key:test.get(key) for key in ("id","serial","model","part","repeat_no")}
    general.update(operator=test.get("operator") or actor,shift=test.get("shift") or shift,
                   mode=snapshot.get("machine_mode",snapshot.get("mode")),bench_status=snapshot.get("bench_status"),
                   sequence_on=snapshot.get("sequence_on"),step=snapshot.get("step"))
    return {**snapshot,"_fault_history":{"definition":dict(catalog.get(str(fid),{})),
                                         "general":general}}

def history_row(row,catalog):
    try:payload=json.loads(row["payload"])
    except (TypeError,ValueError):payload={}
    if not isinstance(payload,dict):payload={}
    context=payload.get("_fault_history")
    if not isinstance(context,dict):context={}
    definition=context.get("definition") or catalog.get(str(row["fault_id"]),{})
    general=context.get("general")
    if not isinstance(general,dict):
        general={key:payload.get(key) for key in ("serial","model","part","repeat_no","operator","shift","mode","bench_status","sequence_on","step")}
    tracked=row.get("tracked") is not None
    cleared=row.get("cleared")
    uncertain=bool(row.get("uncertain"))
    duration=None
    if tracked and cleared:
        try:duration=max(0,(datetime.fromisoformat(cleared)-datetime.fromisoformat(row["captured"])).total_seconds())
        except (ValueError,TypeError):uncertain=True
    return {"id":str(row["id"]),"fault_id":row["fault_id"],"captured":row["captured"],
            "cleared":cleared,"duration_s":duration,"uncertain":uncertain,
            "status":("Cleared (observed)" if cleared and uncertain else "Cleared" if cleared else "Open / unconfirmed") if tracked else "Unknown (legacy)",
            "name":definition.get("name","Unknown fault"),"cause":definition.get("cause","Not configured"),
            "remedy":definition.get("remedy","Not configured"),"general":general,
            "definition_source":"recorded" if context.get("definition") else "current catalog"}

def summarize_faults(rows):
    groups={};total=closed=opened=unknown=uncertain=0
    for row in rows:
        total+=1
        key=row["fault_id"]
        g=groups.setdefault(key,{"fault_id":key,"name":row["name"],"count":0,"closed":0,
                                  "open":0,"unknown":0,"uncertain":0,"timed_count":0,"total_s":0,"max_s":None})
        g["count"]+=1
        if row["status"]=="Unknown (legacy)":unknown+=1;g["unknown"]+=1
        elif row["cleared"]:closed+=1;g["closed"]+=1
        else:opened+=1;g["open"]+=1
        if row["uncertain"]:uncertain+=1;g["uncertain"]+=1
        d=row["duration_s"]
        if d is not None and not row["uncertain"]:
            g["timed_count"]+=1;g["total_s"]+=d;g["max_s"]=max(g["max_s"] or 0,d)
    values=sorted(groups.values(),key=lambda g:(-g["count"],g["fault_id"]))
    for g in values:g["avg_s"]=g["total_s"]/g["timed_count"] if g["timed_count"] else None
    n=sum(g["timed_count"] for g in values);seconds=sum(g["total_s"] for g in values)
    return {"total":total,"closed":closed,"open":opened,"unknown":unknown,"uncertain":uncertain,
            "timed_count":n,"total_s":seconds,"avg_s":seconds/n if n else None,"groups":values}
