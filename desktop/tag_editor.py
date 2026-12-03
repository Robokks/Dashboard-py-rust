"""Offline SLMP engineering map. Saving a draft never changes the active acquisition plan."""
from copy import deepcopy
import json
import re
from .plc_blocks import PlcReadPlan

GROUPS = ("Calibration", "SystemSetup", "TripLimits", "Recipe", "PCWrite", "Telegram", "Report", "Fault")
KINDS = ("real32", "int16", "uint16", "int32", "uint32", "boolean", "string")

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
    return {"blocks": blocks, "rows": rows}

def validate_map(value):
    if not isinstance(value, dict) or set(value) != {"blocks", "rows"}:
        raise ValueError("Invalid SLMP map")
    blocks, rows = value["blocks"], value["rows"]
    if not isinstance(blocks, dict) or set(blocks) != {"telegram", "fault"}:
        raise ValueError("Both read blocks are required")
    if not isinstance(rows, list) or len(rows) > 10000:
        raise ValueError("Invalid mapping size")
    compiled = deepcopy(blocks)
    for block in compiled.values():
        if not isinstance(block, dict) or set(block) != {"start", "count", "word_order"}:
            raise ValueError("Invalid read block fields")
        if block["word_order"] not in ("low_first", "high_first"):
            raise ValueError("Invalid word order")
        block["fields"] = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"sheet", "name", "address", "type", "count", "source"}:
            raise ValueError("Invalid mapping row")
        group, name, addr, kind, count, source = (row[k] for k in ("sheet","name","address","type","count","source"))
        if group not in GROUPS or not isinstance(name, str) or not name.strip() or len(name)>128:
            raise ValueError("Invalid group or tag name")
        if not isinstance(addr, str) or not re.fullmatch(r"[DM][0-9]{1,7}", addr):
            raise ValueError("Use D word or M bit addresses in this draft")
        if kind not in KINDS or type(count) is not int or not 1 <= count <= 10000:
            raise ValueError("Invalid data type or array length")
        if not isinstance(source, str) or len(source)>256 or (group,name) in seen:
            raise ValueError("Invalid source or duplicate name")
        if addr.startswith("M") and kind != "boolean":
            raise ValueError("M bit addresses require Boolean type")
        seen.add((group,name))
        if group in ("Telegram","Fault"):
            compiled[group.lower()]["fields"].append({k:row[k] for k in ("name","address","type","count")})
    PlcReadPlan(compiled)
    return deepcopy(value)

class MappingDraft:
    def __init__(self, path, profile):
        self.path = path
        self.default = default_map(profile)

    def load(self):
        return validate_map(json.loads(self.path.read_text(encoding="utf8")) if self.path.exists() else self.default)

    def save(self, value):
        checked = validate_map(value)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(checked, indent=2), encoding="utf8")
        tmp.replace(self.path)
        return checked
