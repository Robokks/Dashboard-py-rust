"""Import/export one PLC tag group without saving or changing live acquisition."""
from copy import deepcopy
from io import BytesIO
import re
from zipfile import ZipFile
from openpyxl import Workbook, load_workbook
from .tag_editor import GROUPS, validate_map
from .tag_workbook import SHEETS, FIELDS, validate_tags
from .plc_engineering import TAG_HEADERS, BLOCK_HEADERS
from .report_bindings import normal, report_binding
from .plc_blocks import address, WIDTHS

MAX_BYTES = 4 * 1024 * 1024
ARRAY_GROUPS = {"Telegram","Fault","DI","DO","AI","AO"}

def check_group(mode,group):
    if mode not in ("simulator","slmp","hardware") or group not in (SHEETS if mode=="simulator" else GROUPS):
        raise ValueError("Unknown mapping mode or tag group")

def export_group(value, mode, group):
    check_group(mode,group)
    headers=FIELDS if mode=="simulator" else TAG_HEADERS
    rows=value if mode=="simulator" else value["rows"]
    book=Workbook();ws=book.active;ws.title=group;ws.append(headers)
    for row in rows:
        if row["sheet"]==group:
            ws.append([row.get(k) for k in headers])
    if mode!="simulator" and group in ARRAY_GROUPS:
        ws=book.create_sheet("ReadBlocks");ws.append(BLOCK_HEADERS)
        b=value["blocks"].get(group.lower())
        if b:ws.append([group.lower(),b["array_address"],b.get("word_order")])
    for ws in book:
        ws.freeze_panes="A2"
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                if isinstance(cell.value,str):cell.data_type="s"
        for col,width in zip("ABCDEF",(34,24,18,18,16,36)):ws.column_dimensions[col].width=width
    out=BytesIO();book.save(out);book.close();return out.getvalue()

def read_workbook(data, wanted):
    if not data or len(data)>MAX_BYTES:raise ValueError("Workbook must be 1 byte to 4 MB")
    if data.startswith(b"PK"):
        with ZipFile(BytesIO(data)) as z:
            if len(z.infolist())>100 or sum(i.file_size for i in z.infolist())>32*1024*1024:raise ValueError("Workbook expansion limit exceeded")
        book=load_workbook(BytesIO(data),read_only=True,data_only=False)
        try:
            return {n:read_xlsx(book[n]) for n in select_sheets(book.sheetnames,wanted)}
        finally:book.close()
    if data.startswith(bytes.fromhex("D0CF11E0A1B11AE1")):
        import xlrd
        book=xlrd.open_workbook(file_contents=data,on_demand=True)
        try:
            out={}
            for n in select_sheets(book.sheet_names(),wanted):
                ws=book.sheet_by_name(n)
                if ws.nrows>10001 or ws.ncols>16:raise ValueError("Invalid workbook dimensions")
                out[n]=[[None if c.ctype in (xlrd.XL_CELL_EMPTY,xlrd.XL_CELL_BLANK) else c.value for c in ws.row(i)] for i in range(ws.nrows)]
            return out
        finally:book.release_resources()
    raise ValueError("Select an Excel .xls or .xlsx workbook")

def select_sheets(names,wanted):
    aliases={"SystemSetup":{"systemsetup"},
             "TripLimits":{"triplimits"},"Recipe":{"recipe","profilerecipe","profile"},
             "PCWrite":{"pcwrite","plcwrite"},"DI":{"di","digitalinputs","digitalinputsdi"},
             "DO":{"do","digitaloutputs","digitaloutputsdo"},"AI":{"ai","analoginputs","analoginputsai"},
             "AO":{"ao","analogoutputs","analogoutputsao"},"Fault":{"fault","faults","faultarray"}}
    keys=aliases.get(wanted,{normal(wanted).replace("_","")})
    matches=[n for n in names if normal(n).replace("_","") in keys]
    if len(matches)!=1:
        others=[n for n in names if normal(n)!="readblocks"]
        if len(others)==1:matches=others
        else:raise ValueError("Workbook has no unique "+wanted+" sheet")
    blocks=[n for n in names if normal(n)=="readblocks"]
    if len(blocks)>1:raise ValueError("Duplicate ReadBlocks sheet")
    return matches+blocks

def read_xlsx(ws):
    if (ws.max_row or 0)>10001 or (ws.max_column or 0)>16:raise ValueError("Invalid workbook dimensions")
    out=[]
    for row in ws.iter_rows():
        if any(c.data_type in ("f","e") for c in row):raise ValueError("Formula/error cells not supported")
        out.append([c.value for c in row])
    return out

COLUMN_ALIASES={
    "name":"name","tag_name":"name","parameter":"name",
    "address":"address","plc_address":"address",
    "index":"index","local_index":"index","local_word_index":"index","local_bit_index":"index",
    "type":"type","data_type":"type","count":"count","array_count":"count","source":"source","binding":"source","source_binding":"source",
    "group":"group","array_address":"array_address","word_order":"word_order",
    "s_no":None,"sno":None,"sl_no":None
}
def records(raw, required, allowed):
    if not raw:raise ValueError("Empty workbook sheet")
    columns=[]
    for v in raw[0]:
        n=normal(v)
        if not n:columns.append(None);continue
        if n not in COLUMN_ALIASES:raise ValueError("Unknown column: "+str(v))
        k=COLUMN_ALIASES[n]
        if k and (k not in allowed or k in columns):raise ValueError("Unexpected or duplicate column: "+str(v))
        columns.append(k)
    if not set(required)<=set(columns):raise ValueError("Missing required columns: "+", ".join(sorted(set(required)-set(columns))))
    out=[]
    for row in raw[1:]:
        if all(v is None or v=="" for v in row):continue
        out.append({k:v for k,v in zip(columns,row) if k})
    return out

def integer(v,label):
    if type(v) in (int,float) and v==int(v):return int(v)
    if isinstance(v,str) and re.fullmatch(r"[0-9]+",v.strip()):return int(v)
    raise ValueError("Invalid "+label)

def parse_group(data,mode,group):
    check_group(mode,group)
    sheets=read_workbook(data,group)
    raw=next(v for k,v in sheets.items() if normal(k)!="readblocks")
    found=records(raw,("name","type"),set(TAG_HEADERS))
    rows=[];seen=set()
    for r in found:
        name=r.get("name")
        if not isinstance(name,str) or not name.strip():raise ValueError("Tag name required")
        name=name.strip()
        if name.casefold() in seen:raise ValueError("Duplicate imported tag: "+name)
        seen.add(name.casefold())
        kind=normal(r["type"])
        if mode!="simulator":kind={"real":"real32","float":"real32","float32":"real32","int":"int16","bool":"boolean"}.get(kind,kind)
        else:kind={"real32":"real","int":"integer","int16":"integer","bool":"boolean"}.get(kind,kind)
        src=r.get("source") or ""
        if not isinstance(src,str):raise ValueError("Source must be text")
        src=src.strip()
        if group=="Report" and (not src or normal(src)==normal(name)) and normal(src or name) not in ("lh_press_position_result","rh_press_position_result","lh_press_load_result","rh_press_load_result"):
            src=report_binding(name) or src
        row={"sheet":group,"name":name,"type":kind,"count":integer(r["count"],"count") if r.get("count") not in (None,"") else 1,"source":src}
        addr=r.get("address");idx=r.get("index")
        if (addr not in (None,""))==(idx not in (None,"")):raise ValueError("Include exactly one address or index for "+name)
        if idx not in (None,""):row["index"]=integer(idx,"index")
        else:
            if not isinstance(addr,str):raise ValueError("PLC address must be text: "+name)
            row["address"]=addr.strip().upper() if mode!="simulator" else addr.strip()
        rows.append(row)
    if not rows:raise ValueError("No tags found; no configuration changed")
    block_present=False;block=None
    if mode!="simulator" and group in ARRAY_GROUPS:
        for k,raw in sheets.items():
            if normal(k)!="readblocks":continue
            candidates=records(raw,BLOCK_HEADERS,set(BLOCK_HEADERS))
            selected=[b for b in candidates if normal(b["group"])==group.lower()]
            if len(selected)>1:raise ValueError("Duplicate selected read block")
            # An empty exported ReadBlocks sheet explicitly describes no array.
            if selected:
                b=selected[0];block_present=True
                block={"array_address":str(b["array_address"] or "").strip().upper()}
                if group not in ("DI","DO"):block["word_order"]=b["word_order"]
            elif not candidates:block_present=True
    return rows,block_present,block

def import_group(data,mode,group,value,strategy):
    if strategy not in ("replace","merge"):raise ValueError("Select Replace or Merge")
    incoming,present,block=parse_group(data,mode,group)
    candidate=deepcopy(value)
    rows=candidate if mode=="simulator" else candidate["rows"]
    others=[r for r in rows if r["sheet"]!=group]
    prior=[r for r in rows if r["sheet"]==group]
    if present:
        key=group.lower()
        if strategy=="merge" and prior and candidate["blocks"].get(key)!=block:
            raise ValueError("Array changed; use Replace to avoid remapping existing indexes")
        if block is None:candidate["blocks"].pop(key,None)
        else:candidate["blocks"][key]=block
    if strategy=="merge":
        merged={r["name"].casefold():r for r in prior}
        for r in incoming:merged[r["name"].casefold()]=r
        selected=list(merged.values())
    else:selected=incoming
    rows[:]=others+selected
    if mode=="simulator":validate_tags(rows)
    else:validate_map(candidate,partial=mode=="hardware")
    if group=="Report":
        keys=[r["source"] or r["name"] for r in selected]
        if len(set(map(normal,keys)))!=len(keys):raise ValueError("Duplicate report binding")
        if mode!="simulator":
            intervals=[]
            for row in selected:
                if row["type"] not in WIDTHS or not row["address"].startswith("D"):raise ValueError("Report fields require numeric D-word data")
                start=address(row["address"]);end=start+WIDTHS[row["type"]]*row["count"]
                if end-start>960:raise ValueError("Report field exceeds block limit")
                intervals.append((start,end))
            intervals.sort()
            if any(second[0]<first[1] for first,second in zip(intervals,intervals[1:])):raise ValueError("Overlapping Report addresses")
    return {"value":candidate,"imported":len(incoming),"total":len(selected)}
