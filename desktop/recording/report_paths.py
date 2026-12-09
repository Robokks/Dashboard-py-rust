"""Consistent report filenames and project-local export destinations."""
from datetime import date
from pathlib import Path
import os
import re

def safe_component(value, fallback="Unknown"):
    # ASCII names are safe in HTTP headers and Windows paths.
    text=re.sub(r"[^A-Za-z0-9_-]+","_",str(value if value is not None else "")).strip("_-")
    return text[:80] or fallback

def date_part(value):
    return date.fromisoformat(str(value)).strftime("%d-%m-%Y")

def period_name(filters, rows):
    start,end=filters.get("from_date"),filters.get("to_date")
    if start and end:
        return date_part(start) if start==end else date_part(start)+"_to_"+date_part(end)
    if start:return "From_"+date_part(start)
    if end:return "To_"+date_part(end)
    days=sorted({str(r.get("started"))[:10] for r in rows if r.get("started")})
    if not days:return "All_Dates"
    return date_part(days[0]) if len(days)==1 else date_part(days[0])+"_to_"+date_part(days[-1])

def export_filename(rows, mode, filters, fmt, demo=False):
    if fmt not in ("xlsx","pdf"):raise ValueError("Invalid export format")
    prefix="DEMO_" if demo else ""
    if mode=="reports" and len(rows)==1:
        row=rows[0]
        serial=safe_component(row.get("serial"))
        repeat=row.get("repeat_no")
        stamp=str(row.get("started") or "")[:10]
        suffix="_"+date_part(stamp) if stamp else ""
        if repeat is not None:suffix+="_Repeat_"+safe_component(repeat)
        stem="Individual_Report_"+serial+suffix
    else:
        kind={"reports":"Batch_Report","summary":"Summary_Report","spc":"SPC_Report"}[mode]
        stem=kind+"_"+period_name(filters,rows)
    return prefix+stem+"."+fmt

def suggested_destination(project_id, filename):
    """Return a default save-dialog path; no existing file is overwritten here."""
    name=str(filename)
    if not re.fullmatch(r"(?:DEMO_)?(?:Individual|Batch|Summary|SPC)_Report_[A-Za-z0-9_-]+\.(?:xlsx|pdf)",name):
        return None
    demo=name.startswith("DEMO_")
    kind=name.removeprefix("DEMO_").split("_",1)[0]
    fmt="Excel" if name.endswith(".xlsx") else "PDF"
    root=Path(os.getenv("DASHBOARD_DATA",str(Path.home()/".dashboard-sim")))/project_id/"reports"
    if demo:root=root/"Demo"
    folder=root/fmt/kind
    folder.mkdir(parents=True,exist_ok=True)
    return folder/name
