"""Offline communication settings and typed PLC map workbook (no hardware access)."""
from io import BytesIO
from zipfile import ZipFile
import ipaddress
import json
from openpyxl import Workbook, load_workbook
from .tag_editor import GROUPS, validate_map, normalize_word_type

DEFAULT = {"engine":"internal","protocol":"slmp","slmp":{"ip":"","port":5000},"s7":{"ip":"","port":102,"rack":0,"slot":1},"poll_ms":50,"timeout_ms":1000}
BLOCK_HEADERS = ("group","array_address","word_order")
TAG_HEADERS = ("name","address","index","type","count","source")

def validate_connection(value):
    if isinstance(value,dict) and "engine" not in value:value={**value,"engine":"internal"}
    if not isinstance(value,dict) or set(value)!=set(DEFAULT) or value["protocol"] not in ("slmp","s7") or value["engine"] not in ("internal","virtual_slmp","real_slmp"):
        raise ValueError("Invalid PLC communication configuration")
    for protocol, keys in (("slmp",{"ip","port"}),("s7",{"ip","port","rack","slot"})):
        cfg=value[protocol]
        if not isinstance(cfg,dict) or set(cfg)!=keys or not isinstance(cfg["ip"],str):
            raise ValueError("Invalid protocol settings")
        if cfg["ip"]:
            ipaddress.IPv4Address(cfg["ip"])
        if type(cfg["port"]) is not int or not 1<=cfg["port"]<=65535:
            raise ValueError("TCP port must be 1–65535")
    for key, lo, hi in (("rack",0,7),("slot",0,31)):
        if type(value["s7"][key]) is not int or not lo<=value["s7"][key]<=hi:
            raise ValueError("Invalid S7 rack or slot")
    for key,lo,hi in (("poll_ms",10,60000),("timeout_ms",100,10000)):
        if type(value[key]) is not int or not lo<=value[key]<=hi:
            raise ValueError("Invalid polling interval or timeout")
    if value["engine"]=="virtual_slmp" and (value["protocol"]!="slmp" or value["slmp"]["ip"]!="127.0.0.1"):
        raise ValueError("Virtual SLMP requires protocol SLMP and 127.0.0.1")
    if value["engine"]=="real_slmp":
        if value["protocol"]!="slmp" or not value["slmp"]["ip"]:raise ValueError("Real PLC requires SLMP and PLC IPv4 address")
        ip=ipaddress.IPv4Address(value["slmp"]["ip"])
        if ip.is_loopback or ip.is_unspecified or ip.is_multicast or int(ip)==0xffffffff:raise ValueError("Enter the real PLC unicast IPv4 address")
    return value

def load_connection(path):
    return validate_connection(json.loads(path.read_text(encoding="utf8"))) if path.exists() else json.loads(json.dumps(DEFAULT))

def save_connection(path,value):
    checked=validate_connection(value)
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(checked,indent=2),encoding="utf8")
    tmp.replace(path)
    return checked

def export_plc_map(mapping,*,partial=False):
    mapping=validate_map(mapping,partial=partial)
    book=Workbook()
    ws=book.active;ws.title="ReadBlocks";ws.append(BLOCK_HEADERS)
    for key,block in mapping["blocks"].items():
        ws.append((key,block["array_address"],block.get("word_order")))
    for group in GROUPS:
        ws=book.create_sheet(group);ws.append(TAG_HEADERS)
        for row in mapping["rows"]:
            if row["sheet"]==group:
                ws.append([row.get(k) for k in TAG_HEADERS])
    for ws in book:
        ws.freeze_panes="A2"
        for cell in ws[1]:
            cell.font=cell.font.copy(bold=True)
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                if isinstance(cell.value,str):cell.data_type="s"
        for col,width in zip("ABCDEF",(30,24,18,18,12,32)):
            ws.column_dimensions[col].width=width
    out=BytesIO();book.save(out);book.close();return out.getvalue()

def import_plc_map(data,*,partial=False):
    if len(data)>4*1024*1024:raise ValueError("Workbook exceeds 4 MB")
    with ZipFile(BytesIO(data)) as z:
        if len(z.infolist())>100 or sum(i.file_size for i in z.infolist())>32*1024*1024:
            raise ValueError("Workbook expansion limit exceeded")
    book=load_workbook(BytesIO(data),read_only=True,data_only=False)
    result={"blocks":{},"rows":[]}
    def records(name,headers):
        if name not in book.sheetnames:raise ValueError("Missing sheet: "+name+"; export the PLC workbook template first")
        ws=book[name]
        if (ws.max_column or 0)>len(headers) or (ws.max_row or 0)>10001:raise ValueError("Invalid workbook dimensions")
        rows=ws.iter_rows()
        if tuple(c.value for c in next(rows,()))!=headers:raise ValueError("Incorrect headers: "+name)
        for cells in rows:
            if all(c.value is None for c in cells):continue
            if any(c.data_type=="f" for c in cells):raise ValueError("Formula cells not supported")
            yield dict(zip(headers,(c.value for c in cells)))
    try:
        for row in records("ReadBlocks",BLOCK_HEADERS):
            key=row["group"]
            if key not in ("telegram","fault","di","do","ai","ao") or key in result["blocks"]:raise ValueError("Invalid or duplicate read block")
            block={"array_address":row["array_address"]}
            if key in ("telegram","fault","ai","ao"):block["word_order"]=row["word_order"]
            result["blocks"][key]=block
        for group in GROUPS:
            if group in ("AI","AO") and group not in book.sheetnames:continue
            for row in records(group,TAG_HEADERS):
                if len(result["rows"])>=10000:raise ValueError("Too many PLC tags")
                local=group.lower() in result["blocks"] and group in ("Telegram","Fault","DI","DO","AI","AO")
                if row["address" if local else "index"] is not None:raise ValueError("Use address or local index, not both")
                result["rows"].append({"sheet":group,"name":row["name"],"type":normalize_word_type(row["type"]),"count":row["count"],"source":row["source"] or "",("index" if local else "address"):row["index" if local else "address"]})
        return validate_map(result,partial=partial)
    finally:book.close()
