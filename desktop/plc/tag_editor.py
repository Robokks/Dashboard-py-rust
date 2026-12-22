"""Offline SLMP engineering map. Saving a draft never changes the active acquisition plan."""
from copy import deepcopy
import json
import re
from .plc_blocks import PlcReadPlan, address, WIDTHS
from .digital_acquisition import DigitalReadPlan
from .analog_acquisition import AnalogReadPlan

GROUPS = ("Calibration", "SystemSetup", "TripLimits", "Recipe", "PCWrite", "Telegram", "Report", "Fault", "DI", "DO", "AI", "AO")
KINDS = ("real32", "int16", "uint16", "int32", "uint32", "int64", "uint64", "boolean", "string")

def normalize_word_type(kind):
    """Workbook aliases only; never infer a PLC type from a tag name."""
    if not isinstance(kind,str):return kind
    key=kind.strip().lower()
    return {"real":"real32","float":"real32","float32":"real32","integer":"int16",
            "int":"int16","uint":"uint16","word":"uint16","dint":"int32","udint":"uint32",
            "dword":"uint32","bool":"boolean"}.get(key,key)

def default_map(profile):
    blocks = deepcopy(profile.get("plc_read_blocks", {
        "telegram": {"start": "D1600", "count": 200, "word_order": "low_first", "fields": []},
        "fault": {"start": "D1500", "count": 50, "word_order": "low_first",
                  "fields": [{"name": "faults", "address": "D1500", "type": "int16", "count": 50}]}
    }))
    rows = []
    for group, key in (("Telegram", "telegram"), ("Fault", "fault")):
        for f in blocks[key].pop("fields"):
            rows.append({"sheet": group, "name": f["name"], "address": f["address"],
                         "type": f["type"], "count": f.get("count", 1), "source": f["name"]})
    return migrate({"blocks": blocks, "rows": rows})

def parse_array(value):
    """D1600[20] denotes 20 consecutive 16-bit SLMP registers."""
    match = re.fullmatch(r"(D[0-9]{1,7})\[([1-9][0-9]{0,2})\]", value) if isinstance(value, str) else None
    if not match or int(match[2]) > 960:
        raise ValueError("Use array address D1600[20], 1–960 words")
    return match[1], int(match[2])

def migrate(value):
    """Upgrade existing drafts without changing their acquisition ranges."""
    value = deepcopy(value)
    for group, block in value["blocks"].items():
        if "array_address" not in block:
            base = address(block["start"])
            for row in value["rows"]:
                if row["sheet"].lower() == group and "address" in row:
                    row["index"] = address(row.pop("address")) - base
            block["array_address"] = f'{block.pop("start")}[{block.pop("count")}]'
    return value

def compile_map(value,*,partial=False):
    if not isinstance(value, dict) or set(value) != {"blocks", "rows"}:
        raise ValueError("Invalid SLMP map")
    blocks, rows = value["blocks"], value["rows"]
    if not isinstance(blocks, dict) or (not partial and not {"telegram", "fault"} <= set(blocks)) or set(blocks) - {"telegram", "fault", "di", "do", "ai", "ao"}:
        raise ValueError("Both read arrays are required")
    if not isinstance(rows, list) or len(rows) > 10000:
        raise ValueError("Invalid mapping size")
    compiled, digital_arrays = {}, {}
    for key, block in blocks.items():
        if key in ("di", "do"):
            if not isinstance(block, dict) or set(block) != {"array_address"}:
                raise ValueError("Invalid digital array fields")
            digital_arrays[key] = block
            continue
        if not isinstance(block, dict) or set(block) != {"array_address", "word_order"}:
            raise ValueError("Invalid array fields")
        if block["word_order"] not in ("low_first", "high_first"):
            raise ValueError("Invalid word order")
        start, count = parse_array(block["array_address"])
        compiled[key] = {"start": start, "count": count, "word_order": block["word_order"], "fields": []}
    seen = set()
    report_ranges=[]
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid mapping row")
        group = row.get("sheet")
        local = group in ("Telegram", "Fault") or group in ("AI", "AO") and group.lower() in compiled
        digital_local = group in ("DI", "DO") and group.lower() in digital_arrays
        if set(row) != {"sheet", "name", "index" if local or digital_local else "address", "type", "count", "source"}:
            raise ValueError("Invalid mapping row")
        name, kind, count, source = (row[k] for k in ("name","type","count","source"))
        if group not in GROUPS or not isinstance(name, str) or not name.strip() or len(name)>128:
            raise ValueError("Invalid group or tag name")
        if kind not in KINDS or type(count) is not int or not 1 <= count <= 10000:
            raise ValueError("Invalid data type or array length")
        if not isinstance(source, str) or len(source)>256 or (group,name) in seen:
            raise ValueError("Invalid source or duplicate name")
        seen.add((group,name))
        if local:
            idx = row["index"]
            if group.lower() not in compiled:raise ValueError("Configure the read array for "+group)
            b = compiled[group.lower()]
            if kind not in WIDTHS or type(idx) is not int or not 0 <= idx < b["count"]:
                raise ValueError("Invalid local word index or data type")
            b["fields"].append({"name":name,"address":f'D{address(b["start"])+idx}',"type":kind,"count":count})
        elif group in ("AI", "AO"):
            if kind not in WIDTHS or count!=1:raise ValueError("AI/AO requires scalar numeric type")
            address(row["address"])
        elif group in ("DI", "DO"):
            # Validated as a read-only digital channel below, never as a write field.
            pass
        else:
            addr = row["address"]
            if not isinstance(addr, str) or not re.fullmatch(r"[DM][0-9]{1,7}", addr):
                raise ValueError("Use D word or M bit addresses in this draft")
            if addr.startswith("M") and kind != "boolean":
                raise ValueError("M bit addresses require Boolean type")
            if group=="Report":
                if not addr.startswith("D") or kind not in WIDTHS:
                    raise ValueError("Report fields require a configured numeric D-word type")
                start=address(addr);end=start+WIDTHS[kind]*count
                if end-start>960:raise ValueError("Report field exceeds block limit")
                report_ranges.append((start,end))
    report_ranges.sort()
    if any(b[0]<a[1] for a,b in zip(report_ranges,report_ranges[1:])):
        raise ValueError("Overlapping Report addresses")
    analog=AnalogReadPlan(compiled,rows)
    return PlcReadPlan(compiled, digital=DigitalReadPlan(rows, digital_arrays), analog=analog, partial=partial)

def normalize_adapter_binding(value):
    """Canonicalize only the explicitly configured adapter event identifier.

    Text fields in old saved maps can contain invisible outer whitespace.
    Never infer the binding from a display name or change any PLC address,
    data type, count, or other event binding.
    """
    result=deepcopy(value)
    if isinstance(result,dict) and isinstance(result.get("rows"),list):
        for row in result["rows"]:
            if not isinstance(row,dict) or row.get("sheet")!="PCWrite":continue
            source=row.get("source")
            if isinstance(source,str) and source.strip().casefold()=="adapter_selection":
                row["source"]="adapter_selection"
    return result


def validate_map(value,*,partial=False):
    value=normalize_adapter_binding(value)
    compile_map(value,partial=partial)
    return value

class MappingDraft:
    def __init__(self, path, profile, *, partial=False):
        self.path = path
        self.partial=partial
        self.default = {"blocks":{},"rows":[]} if partial else default_map(profile)

    def load(self):
        return validate_map(migrate(json.loads(self.path.read_text(encoding="utf8"))) if self.path.exists() else self.default,partial=self.partial)

    def save(self, value):
        checked = validate_map(value,partial=self.partial)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(checked, indent=2), encoding="utf8")
        tmp.replace(self.path)
        return checked
