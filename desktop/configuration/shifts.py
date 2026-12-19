"""Daily plant shift schedule in IST; independent of PC timezone and PLC feedback."""
import json
import re
from datetime import datetime,timezone,timedelta
from pathlib import Path
from copy import deepcopy

IST=timezone(timedelta(hours=5,minutes=30),"IST")
DEFAULT=[{"name":"A","start":"06:00","end":"14:00"},
         {"name":"B","start":"14:00","end":"22:00"},
         {"name":"C","start":"22:00","end":"06:00"}]

def minute(value):
    if not isinstance(value,str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",value):
        raise ValueError("Enter time in HH:MM (24-hour format)")
    h,m=map(int,value.split(":"))
    return h*60+m

def contains(start,end,at):
    return start<=at<end if start<end else at>=start or at<end

def validate(rows):
    if not isinstance(rows,list) or not 1<=len(rows)<=12:raise ValueError("Configure 1 to 12 shifts")
    result=[];names=set();occupied=set()
    for row in rows:
        if not isinstance(row,dict) or set(row)!={"name","start","end"}:raise ValueError("Invalid shift entry")
        name=row["name"]
        if not isinstance(name,str) or not name.strip() or len(name.strip())>32 or any(ord(c)<32 for c in name):
            raise ValueError("Shift name must contain 1–32 printable characters")
        name=name.strip()
        if name.casefold() in names:raise ValueError("Duplicate shift name: "+name)
        names.add(name.casefold())
        start,end=minute(row["start"]),minute(row["end"])
        if start==end:raise ValueError("Start and end must differ: "+name)
        period={i for i in range(1440) if contains(start,end,i)}
        if occupied & period:raise ValueError("Overlapping shift: "+name)
        occupied.update(period)
        result.append({"name":name,"start":row["start"],"end":row["end"]})
    return result

def current(rows,when=None):
    local=(when or datetime.now(timezone.utc)).astimezone(IST)
    at=local.hour*60+local.minute
    for row in rows:
        if contains(minute(row["start"]),minute(row["end"]),at):return row["name"]
    return "UNASSIGNED"

class ShiftSchedule:
    def __init__(self,root):
        self.path=Path(root)/"shifts.json"
        self.rows=validate(json.loads(self.path.read_text(encoding="utf8"))) if self.path.exists() else deepcopy(DEFAULT)
    def current(self):return current(self.rows)
    def save(self,rows):
        checked=validate(rows)
        temp=self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(checked,indent=2),encoding="utf8")
        temp.replace(self.path)
        self.rows=checked
        return checked
