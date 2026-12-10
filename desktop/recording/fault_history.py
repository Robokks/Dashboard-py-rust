"""Read-only fault occurrence history, with IST date filtering and legacy fallback."""
import json
from datetime import date,datetime,time,timedelta,timezone
from desktop.configuration.shifts import IST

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
                   mode=snapshot.get("mode"),bench_status=snapshot.get("bench_status"),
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
    return {"id":str(row["id"]),"fault_id":row["fault_id"],"captured":row["captured"],
            "name":definition.get("name","Unknown fault"),"cause":definition.get("cause","Not configured"),
            "remedy":definition.get("remedy","Not configured"),"general":general,
            "definition_source":"recorded" if context.get("definition") else "current catalog"}
