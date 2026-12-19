"""Compile configurable PLC block maps once, then decode raw word arrays.

The acquisition adapter owns block reads; no tag may issue a network read.
Word order is explicit, not inferred from a PLC vendor.
"""
from dataclasses import dataclass
import math
import re
import struct

WIDTHS = {"uint16": 1, "int16": 1, "uint32": 2, "int32": 2, "real32": 2, "uint64": 4, "int64": 4}

def address(value):
    if not isinstance(value, str) or not re.fullmatch(r"D[0-9]{1,7}", value):
        raise ValueError("Invalid D register address")
    return int(value[1:])

def checked_words(words, count):
    if not isinstance(words, (list, tuple)) or len(words) != count:
        raise ValueError("PLC block length mismatch")
    if any(type(v) is not int or not 0 <= v <= 65535 for v in words):
        raise ValueError("Invalid raw PLC word")
    return tuple(words)

def signed16(word):
    return word - 65536 if word >= 32768 else word

@dataclass(frozen=True)
class Field:
    name: str
    offset: int
    kind: str
    count: int
    word_order: str

@dataclass(frozen=True)
class BlockPlan:
    start: str
    count: int
    fields: tuple

    @classmethod
    def compile(cls, config):
        base = address(config["start"])
        count = config["count"]
        if type(count) is not int or not 1 <= count <= 960:
            raise ValueError("Invalid block word count")
        used = set()
        names = set()
        fields = []
        for item in config["fields"]:
            name, kind = item["name"], item["type"]
            if not isinstance(name, str) or not name or name in names or kind not in WIDTHS:
                raise ValueError("Invalid or duplicate PLC field")
            n = item.get("count", 1)
            order = item.get("word_order", config.get("word_order"))
            if type(n) is not int or n < 1 or order not in ("low_first", "high_first"):
                raise ValueError("Invalid field count or word order")
            offset = address(item["address"]) - base
            end = offset + WIDTHS[kind] * n
            if offset < 0 or end > count or used.intersection(range(offset, end)):
                raise ValueError("PLC field outside block or overlaps another field")
            used.update(range(offset, end))
            names.add(name)
            fields.append(Field(name, offset, kind, n, order))
        return cls(config["start"], count, tuple(fields))

    def decode(self, raw):
        words = checked_words(raw, self.count)
        result = {}
        for field in self.fields:
            values = []
            width = WIDTHS[field.kind]
            for i in range(field.count):
                pos = field.offset + i * width
                chunk=words[pos:pos+width]
                if field.word_order=="high_first":chunk=tuple(reversed(chunk))
                bits=sum(word<<(16*j) for j,word in enumerate(chunk))
                if field.kind=="real32":
                    value=struct.unpack("<f",struct.pack("<I",bits))[0]
                    if not math.isfinite(value):value=None
                elif field.kind.startswith("int"):
                    value=bits-(1<<(16*width)) if bits>=1<<(16*width-1) else bits
                else:value=bits
                values.append(value)
            result[field.name] = values[0] if field.count == 1 else values
        return result

class PlcReadPlan:
    """Two contiguous reads per poll; decode locally, publish only complete pairs."""
    def __init__(self, config, digital=None, analog=None, *, partial=False):
        self.digital = digital
        self.analog = analog
        self.telegram = BlockPlan.compile(config["telegram"]) if "telegram" in config or not partial else None
        self.fault = BlockPlan.compile(config["fault"]) if "fault" in config or not partial else None
        if self.fault and (len(self.fault.fields) != 1 or self.fault.fields[0] != Field("faults", 0, "int16", self.fault.count, self.fault.fields[0].word_order)):
            raise ValueError("Fault block must be a complete signed array")

    def decode(self, telegram_words, fault_words):
        result = self.telegram.decode(telegram_words) if self.telegram else {}
        result["faults"] = self.fault.decode(fault_words)["faults"] if self.fault else []
        if self.fault and self.fault.count == 1:
            result["faults"] = [result["faults"]]
        return result

    async def read(self, read_words):
        """read_words(start, count) is a serialized async adapter batch-read."""
        telegram = await read_words(self.telegram.start, self.telegram.count) if self.telegram else ()
        faults = await read_words(self.fault.start, self.fault.count) if self.fault else ()
        return self.decode(telegram, faults)

    async def read_cycle(self, adapter):
        """Complete read-only Telegram, Fault, DI and DO cycle over one adapter."""
        telegram = await adapter.read_block(self.telegram.start, self.telegram.count) if self.telegram else ()
        faults = await adapter.read_block(self.fault.start, self.fault.count) if self.fault else ()
        result = self.decode(telegram, faults)
        cached = {}
        for block,raw in ((self.telegram,telegram),(self.fault,faults)):
            if block:cached.update({("D",address(block.start)+i):word for i,word in enumerate(raw)})
        if self.digital:
            cached=await self.digital.acquire_cache(adapter.read_block,cached,self.analog.points if self.analog else ())
        result["digital_io"]=self.digital.decode(cached) if self.digital else {"DI":[],"DO":[]}
        result["analog_io"]=self.analog.decode(cached) if self.analog else {"AI":[],"AO":[]}
        result["io"]={**result["digital_io"],**result["analog_io"]}
        return result
