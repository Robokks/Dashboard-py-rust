"""Read-only comparison against the same encoded payload used by download."""
from .plc_blocks import BlockPlan, WIDTHS, checked_words
from .plc_transactions import split_address
from ..configuration.dtlg_setup import AvailableValues

GROUPS={"calibration":"Calibration","setup":"SystemSetup","trip_limits":"TripLimits"}

def display_value(raw,kind,address):
    if kind=="boolean":return "TRUE" if raw[0] else "FALSE"
    if kind=="string":
        return bytes(b for word in raw for b in (word&255,word>>8)).rstrip(b"\0").decode("ascii",errors="backslashreplace")
    plan=BlockPlan.compile({"start":address,"count":len(raw),"word_order":"low_first",
        "fields":[{"name":"value","address":address,"type":kind,"count":1}]})
    value=plan.decode(raw)["value"]
    return "Non-finite REAL32" if value is None else str(value)

async def compare(plc,recipe,groups,read_block):
    """Read only configured ranges. Compare raw encoded words (including REAL32 rounding).
    The caller owns connection/idle checks and serialization of individual reads.
    No cached writes, inferred addresses, or write/ACK callbacks are used.
    """
    if not groups or any(group not in GROUPS for group in groups):
        raise ValueError("Select calibration, system setup or trip limits")
    operations=plc.prepare(recipe,groups)
    rows=[]
    for group,transfers in operations:
        memory={};expected={}
        for transfer in transfers:
            raw=await read_block(transfer.address,len(transfer.payload))
            if transfer.device=="D":raw=checked_words(raw,len(transfer.payload))
            elif not isinstance(raw,(list,tuple)) or len(raw)!=len(transfer.payload) or any(type(v) is not bool for v in raw):
                raise ValueError("Invalid bit readback at "+transfer.address)
            for i,(wanted,actual) in enumerate(zip(transfer.payload,raw)):
                key=(transfer.device,transfer.start+i)
                expected[key]=wanted;memory[key]=actual
        for field in plc.mapping["rows"]:
            if field["sheet"]!=GROUPS[group]:continue
            device,start=split_address(field["address"])
            kind,count=field["type"],field["count"]
            source=field["source"] or field["name"]
            if isinstance(recipe[group],AvailableValues) and source in recipe[group].skipped:continue
            source_value=recipe[group][source] if isinstance(recipe[group],dict) else recipe[group]
            width=(count+1)//2 if kind=="string" else WIDTHS.get(kind,1)
            for i in range(1 if kind=="string" else count):
                point=start+i*width
                keys=[(device,point+j) for j in range(width)]
                want=tuple(expected[key] for key in keys);got=tuple(memory[key] for key in keys)
                addr=device+str(point)
                initialized=isinstance(recipe[group],AvailableValues) and source in recipe[group].padded and i>=recipe[group].padded[source]
                rows.append({"group":group,"name":field["name"],"source":field["source"] or field["name"],"initialized":initialized,
                    "index":i if count>1 and kind!="string" else None,"address":addr,"type":kind,
                    "source_value":str(source_value[i] if count>1 and kind!="string" else source_value),
                    "expected":display_value(want,kind,addr),"actual":display_value(got,kind,addr),
                    "expected_raw":list(want),"actual_raw":list(got),"match":want==got})
    for group in groups:
        value=recipe[group]
        if not isinstance(value,AvailableValues):continue
        for f in plc.mapping["rows"]:
            source=f["source"] or f["name"]
            if f["sheet"]!=GROUPS[group] or source not in value.skipped:continue
            rows.append({"group":group,"name":f["name"],"source":source,"index":None,"address":f["address"],"type":f["type"],
                         "source_value":value.skipped[source],"expected":"—","actual":"Not read","expected_raw":[],"actual_raw":[],"match":None,"skipped":True})
    compared=[row for row in rows if not row.get("skipped")]
    matched=sum(row["match"] is True for row in compared)
    return {"rows":rows,"matched":matched,"mismatched":len(compared)-matched,"total":len(rows),
            "checked":len(compared),"skipped":len(rows)-len(compared),
            "initialized":sum(bool(r.get("initialized")) for r in compared)}
