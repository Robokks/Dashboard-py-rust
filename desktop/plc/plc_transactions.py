"""Compile validated, contiguous D-word and M-bit transfers, never implicit writes to gaps.

Transport callbacks must be supplied by the single-owner communication engine.
This module is protocol-neutral; it does not connect to hardware.
"""
from dataclasses import dataclass
import math
import re
import struct
from .plc_blocks import WIDTHS, BlockPlan, checked_words

def split_address(address):
    if not isinstance(address,str) or not re.fullmatch(r"[DM][0-9]{1,7}",address):
        raise ValueError("Invalid device address")
    return address[0], int(address[1:])

@dataclass(frozen=True)
class Transfer:
    device: str
    start: int
    payload: tuple

    @property
    def address(self):
        return self.device+str(self.start)

def encode(field,value):
    kind=field["type"]
    count=field.get("count",1)
    order=field.get("word_order","low_first")
    device,_=split_address(field["address"])
    if type(count) is not int or not 1<=count<=960:
        raise ValueError("Invalid field count")
    if order not in ("low_first","high_first"):
        raise ValueError("Invalid word order")
    if kind=="string":
        if device!="D" or not isinstance(value,str) or "\0" in value:
            raise ValueError("Invalid fixed-length PLC string")
        if field.get("encoding")!="ascii" or field.get("byte_order") not in ("low_first","high_first"):
            raise ValueError("String encoding and byte order must be explicit")
        try:
            data=value.encode("ascii")
        except UnicodeError as exc:
            raise ValueError("Non-ASCII PLC string") from exc
        if len(data)>count:
            raise ValueError(f"PLC string exceeds configured byte capacity at {field['address']}: {len(data)} bytes entered, {count} configured")
        data=data.ljust((count+1)//2*2,b"\0")
        return tuple(int.from_bytes(data[i:i+2],"little" if field["byte_order"]=="low_first" else "big") for i in range(0,len(data),2))
    values=value if count>1 else [value]
    if not isinstance(values,(tuple,list)) or len(values)!=count:
        raise ValueError("PLC array length mismatch")
    result=[]
    for item in values:
        if kind=="boolean":
            if device!="M" or type(item) is not bool:
                raise ValueError("Boolean requires M device and bool value")
            result.append(item)
            continue
        if device!="D" or kind not in WIDTHS:
            raise ValueError("Invalid PLC word data type")
        if kind=="real32":
            if type(item) not in (int,float) or not math.isfinite(item):
                raise ValueError("Invalid Real32 value")
            try:
                bits=struct.unpack("<I",struct.pack("<f",item))[0]
            except (OverflowError,struct.error) as exc:
                raise ValueError("Real32 out of range") from exc
        else:
            size=16*WIDTHS[kind]
            signed=kind.startswith("int")
            lo=-(1<<(size-1)) if signed else 0
            hi=(1<<(size-1))-1 if signed else (1<<size)-1
            if type(item) is not int or not lo<=item<=hi:
                raise ValueError("PLC integer out of range")
            bits=item & ((1<<size)-1)
        words=[(bits>>(16*i))&65535 for i in range(WIDTHS[kind])]
        if order=="high_first":words.reverse()
        result.extend(words)
    return tuple(result)

def expand_serial_events(mapping,values):
    """Fan out one original serial to the configured normal and/or byte-swapped writes."""
    sources={r["source"] or r["name"] for r in mapping["rows"] if r["sheet"]=="PCWrite"}
    if "serial" not in values or "serial_swapped" not in sources:
        return dict(values)
    if "serial_swapped" in values and values["serial_swapped"]!=values["serial"]:
        raise ValueError("Normal and byte-swapped serial writes require the same original serial")
    expanded={}
    for name,value in values.items():
        if name=="serial":
            if "serial" in sources:expanded["serial"]=value
            expanded["serial_swapped"]=value
        elif name!="serial_swapped":
            expanded[name]=value
    return expanded

def plan_writes(fields,values,*,event=False,max_words=960,max_bits=960):
    """Fully encode before execution. Adjacent payloads merge; gaps stay untouched.

    Call once per logical operation; never mix ACK/reset with recipe downloads.
    Event writes accept exactly one configured logical field (including a string).
    """
    if type(max_words) is not int or type(max_bits) is not int or not 1<=max_words<=960 or not 1<=max_bits<=960:
        raise ValueError("Invalid adapter transfer limits")
    names=[f["name"] for f in fields]
    if not names or len(names)!=len(set(names)) or set(values)!=set(names) or (event and len(names)!=1):
        raise ValueError("Invalid write operation fields")
    items=[]
    for field in fields:
        device,start=split_address(field["address"])
        payload=encode(field,values[field["name"]])
        limit=max_words if device=="D" else max_bits
        if len(payload)>limit:
            raise ValueError("Logical field exceeds adapter limit; explicit segmentation required")
        items.append(Transfer(device,start,payload))
    result=[]
    for item in sorted(items,key=lambda x:(x.device,x.start)):
        if result and result[-1].device==item.device:
            previous=result[-1]
            end=previous.start+len(previous.payload)
            if item.start<end:
                raise ValueError("Overlapping PLC write fields")
            limit=max_words if item.device=="D" else max_bits
            if item.start==end and len(previous.payload)+len(item.payload)<=limit:
                result[-1]=Transfer(item.device,previous.start,previous.payload+item.payload)
                continue
        result.append(item)
    return tuple(result)

class DownloadVerificationError(RuntimeError):
    def __init__(self,message,receipts):
        super().__init__(message)
        self.receipts=receipts

async def write_verified(transfers,write_block,read_block,*,receipts=None,verify_consumed=None):
    """Execute one prevalidated operation with raw readback per block.

    Stop on failure; no automatic replay, ACK or rollback. Caller owns session,
    interlocks, sequencing, partial-write recovery and handshake semantics.
    """
    for i,transfer in enumerate(transfers):
        receipt=receipts[i] if receipts is not None else None
        try:
            if receipt is not None:receipt["status"]="writing"
            await write_block(transfer.address,transfer.payload)
            if receipt is not None:receipt["status"]="reading_back"
            raw=await read_block(transfer.address,len(transfer.payload))
            if transfer.device=="D":
                received=checked_words(raw,len(transfer.payload))
            else:
                if not isinstance(raw,(list,tuple)) or len(raw)!=len(transfer.payload) or any(type(x) is not bool for x in raw):
                    raise ValueError("Invalid bit block readback")
                received=tuple(raw)
            if receipt is not None:receipt["actual"]=list(received[:16])
            if received!=transfer.payload:
                # Only the command owner may confirm consumption of a handshake
                # register. Preserve the actual readback; never synthesize a match.
                if verify_consumed is not None and await verify_consumed(transfer,received):
                    if receipt is not None:receipt.update(status="verified_consumed",verified=True,verification="PLC consumed and reset ACK")
                    continue
                if receipt is not None:
                    mismatches=[{"address":transfer.device+str(transfer.start+j),"expected":expected,"actual":actual}
                                for j,(expected,actual) in enumerate(zip(transfer.payload,received)) if expected!=actual]
                    receipt.update(status="mismatch",mismatch_count=len(mismatches),mismatches=mismatches[:20])
                raise RuntimeError("PLC block readback mismatch at "+transfer.address)
            if receipt is not None:receipt.update(status="verified",verified=True,matched_count=len(received))
        except Exception as exc:
            if receipt is not None:
                if receipt["status"]=="writing":receipt["status"]="write_unconfirmed"
                elif receipt["status"]=="reading_back":receipt["status"]="readback_failed"
                receipt["error"]=str(exc) or type(exc).__name__
            raise

class WordReadGroups:
    """Explicit named contiguous read groups, compiled at startup."""
    def __init__(self,groups):
        self.groups={name:tuple(BlockPlan.compile(c) for c in blocks) for name,blocks in groups.items()}
        for plans in self.groups.values():
            names=[f.name for p in plans for f in p.fields]
            if not plans or len(names)!=len(set(names)):
                raise ValueError("Empty read group or duplicate decoded field")

    async def read(self,group,read_words):
        decoded={}
        for plan in self.groups[group]:
            decoded.update(plan.decode(await read_words(plan.start,plan.count)))
        return decoded
