"""Read-only DI/DO plans. Names and addresses come exclusively from the active PLC map."""
from dataclasses import dataclass
import re

GROUPS = ("DI", "DO")
BIT_DEVICES = frozenset(("M", "X", "Y"))

def format_device_address(device, point):
    """Canonical Q-compatible X/Y hexadecimal; D/M decimal."""
    return device + (format(point, "X") if device in ("X", "Y") else str(point))

def check_device_group(group, device):
    if (device == "X" and group != "DI") or (device == "Y" and group != "DO"):
        raise ValueError("Physical X inputs belong to DI; physical Y outputs belong to DO")

def parse_digital_address(value):
    match = re.fullmatch(r"([DMXY])([0-9A-F]{1,7})(?:\.([0-9]{1,2}))?", value) if isinstance(value, str) else None
    if not match:
        raise ValueError("Digital address must be X0, Y0 (hex), M100, D1700 or D1700.0")
    device, word, bit = match.groups()
    bit = None if bit is None else int(bit)
    if bit is not None and (device != "D" or not 0 <= bit <= 15):
        raise ValueError("Packed bits require a D word and decimal bit 0–15")
    if device in ("D", "M") and not word.isdecimal():
        raise ValueError("D/M addresses require decimal digits")
    point = int(word, 16 if device in ("X", "Y") else 10)
    if point >= 1 << 24:
        raise ValueError("Digital address exceeds 24-bit device range")
    return device, point, bit

def parse_digital_array(value):
    match = re.fullmatch(r"([DMXY])([0-9A-F]{1,7})\[([1-9][0-9]{0,2})\]", value) if isinstance(value, str) else None
    if not match or int(match[3]) > 960:
        raise ValueError("Use X0[64], Y0[64], M100[64] or D1700[4] (1–960 points)")
    device, start, _ = parse_digital_address(match[1] + match[2])
    count = int(match[3])
    if start + count > 1 << 24:
        raise ValueError("Digital array exceeds device address range")
    return device, start, count


@dataclass(frozen=True)
class DigitalChannel:
    group: str
    name: str
    address: str
    device: str
    point: int
    bit: int | None

class DigitalReadPlan:
    def __init__(self, rows=(), arrays=None):
        self.arrays = {group.upper(): parse_digital_array(config["array_address"])
                       for group, config in (arrays or {}).items()}
        for group, (device, _, _) in self.arrays.items():
            check_device_group(group, device)
        channels = []
        names = set()
        for row in rows:
            if row["sheet"] not in GROUPS:
                continue
            if row["type"] != "boolean" or row["count"] != 1:
                raise ValueError("DI/DO requires scalar Boolean (count 1)")
            name = row["name"].strip()
            key = (row["sheet"], " ".join(name.split()).casefold())
            if not name or key in names:
                raise ValueError("Duplicate DI/DO channel name")
            names.add(key)
            if row["sheet"] in self.arrays:
                device, start, count = self.arrays[row["sheet"]]
                index = row.get("index")
                if type(index) is not int or not 0 <= index < count * (16 if device == "D" else 1):
                    raise ValueError("Digital local bit index outside configured array")
                point, bit = (start + index // 16, index % 16) if device == "D" else (start + index, None)
                addr = format_device_address(device, point) + (f".{bit}" if bit is not None else "")
            else:
                addr = row["address"]
                device, point, bit = parse_digital_address(addr)
            check_device_group(row["sheet"], device)
            channels.append(DigitalChannel(row["sheet"], name, addr, device, point, bit))
        if len(channels) > 512:
            raise ValueError("Maximum 512 DI/DO channels")
        self.channels = tuple(channels)

    def blocks(self, cached, additional_points=()):
        """Acquire whole configured arrays, including unmapped indexes, reusing cached words."""
        points = {(c.device, c.point) for c in self.channels} | set(additional_points)
        for device, start, count in self.arrays.values():
            points.update((device, start + i) for i in range(count))
        points = sorted(points - set(cached))
        blocks = []
        for device, point in points:
            if blocks and blocks[-1][0] == device and point == blocks[-1][1] + blocks[-1][2] and blocks[-1][2] < 960:
                d, start, count = blocks[-1]
                blocks[-1] = (d, start, count + 1)
            else:
                blocks.append((device, point, 1))
        return blocks

    def decode(self, cache, good=True):
        groups = {g: [] for g in GROUPS}
        for c in self.channels:
            raw = cache.get((c.device, c.point)) if good else None
            value = None
            quality = "stale" if not good else "unavailable"
            if raw is not None:
                if c.device in BIT_DEVICES and type(raw) is bool:
                    value = raw
                elif c.device == "D" and type(raw) is int and 0 <= raw <= 65535:
                    if c.bit is not None:
                        value = bool(raw & (1 << c.bit))
                    elif raw in (0, 1):
                        value = bool(raw)
                quality = "good" if value is not None else "invalid"
            groups[c.group].append({"group": c.group, "name": c.name, "address": c.address,
                "type": "boolean", "scale": 1.0, "offset": 0.0, "unit": "", "word_order": "low_first",
                "raw": [raw] if raw is not None else None, "value": value, "quality": quality})
        return groups

    async def acquire_cache(self, read_block, cached=None, additional_points=()):
        """Read-only serialized batch acquisition, sharing already acquired D words."""
        cache = dict(cached or {})
        for device, start, count in self.blocks(cache, additional_points):
            data = await read_block(format_device_address(device, start), count)
            if len(data) != count:
                raise ValueError("Incomplete DI/DO block")
            if any((type(v) is not bool if device in BIT_DEVICES else type(v) is not int or not 0 <= v <= 65535) for v in data):
                raise ValueError("Invalid DI/DO block data")
            cache.update({(device, start + i): v for i, v in enumerate(data)})
        return cache

    async def read(self, read_block, cached=None):
        return self.decode(await self.acquire_cache(read_block,cached))

    def simulator_snapshot(self, snapshot, memory, overrides=None):
        if not snapshot.get("connected"):
            return self.decode({}, False)
        words = snapshot.get("telegram_words", ())
        faults = snapshot.get("fault_words", ())
        cache = dict(memory)
        cache.update({("D", 1600 + i): v for i, v in enumerate(words)})
        cache.update({("D", 1500 + i): v for i, v in enumerate(faults)})
        # Overrides affect only the simulator digital view, never raw Telegram or write memory.
        for (device,point,bit), value in (overrides or {}).items():
            if bit is None:
                cache[device,point]=value if device in BIT_DEVICES else int(value)
            else:
                raw=cache.get((device,point),0)
                cache[device,point]=(raw | (1<<bit)) if value else (raw & ~(1<<bit))
        return self.decode(cache)
