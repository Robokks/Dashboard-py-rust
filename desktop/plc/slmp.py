"""SLMP binary 3E block adapter for software-in-the-loop qualification.

Supports Q-compatible 24-bit D/M and read-only hexadecimal X/Y addressing, direct CPU route, TCP only.
Non-loopback endpoints require explicit physical mode. Writes default to disabled.
No automatic write retry: a timed-out write has an unknown outcome.
"""
import asyncio
import ipaddress
import struct
from typing import Protocol
from time import monotonic
from .tcp_monitor import TCPMonitor
from .plc_transactions import split_address
from .digital_acquisition import parse_digital_address, format_device_address, BIT_DEVICES

class BlockAdapter(Protocol):
    async def read_block(self,address:str,count:int)->tuple: ...
    async def write_block(self,address:str,payload:tuple)->None: ...
    async def close(self)->None: ...

class SLMPError(RuntimeError):
    def __init__(self,code):
        self.code=code
        super().__init__(f"SLMP end code 0x{code:04X}")

ROUTE=bytes.fromhex("00 FF FF 03 00")
CODES={"D":0xA8,"M":0x90,"X":0x9C,"Y":0x9D}

def split_read_address(addr):
    if isinstance(addr,str) and addr.startswith(("X","Y")):
        device,point,bit=parse_digital_address(addr)
        return device,point
    return split_address(addr)

def request(address,count,payload=None):
    device,offset=split_read_address(address)
    if payload is not None and device in ("X","Y"):
        raise PermissionError("Physical X/Y devices are read-only")
    if type(count) is not int or not 1<=count<=960 or offset+count>1<<24:
        raise ValueError("Invalid SLMP point range")
    command=0x0401 if payload is None else 0x1401
    body=struct.pack("<HHH",4,command,int(device in BIT_DEVICES))+offset.to_bytes(3,"little")+bytes([CODES[device]])+struct.pack("<H",count)
    if payload is not None:
        if not isinstance(payload,(list,tuple)) or len(payload)!=count:
            raise ValueError("Payload length mismatch")
        if device=="D":
            if any(type(v) is not int or not 0<=v<=65535 for v in payload):raise ValueError("Invalid word")
            body+=struct.pack(f"<{count}H",*payload)
        else:
            if any(type(v) is not bool for v in payload):raise ValueError("Invalid bit")
            body+=bytes((int(payload[i])<<4)|(int(payload[i+1]) if i+1<count else 0) for i in range(0,count,2))
    return b"\x50\x00"+ROUTE+struct.pack("<H",len(body))+body

class SLMP3E:
    def __init__(self,host,port,timeout=2.0,*,allow_write=False,physical=False):
        endpoint=ipaddress.ip_address(host)
        if physical and (endpoint.version!=4 or endpoint.is_unspecified or endpoint.is_multicast or endpoint.is_loopback or int(endpoint)==0xffffffff):
            raise ValueError("Real PLC requires a unicast non-loopback IPv4 address")
        if not physical and not endpoint.is_loopback:
            raise ValueError("Hardware connection disabled; use loopback SIL server")
        if type(port) is not int or not 1<=port<=65535 or not 0<timeout<=10:
            raise ValueError("Invalid SLMP endpoint or timeout")
        self.host=host;self.port=port;self.timeout=timeout
        self.allow_write=allow_write;self.physical=physical;self.lock=asyncio.Lock()
        self.reader=None;self.writer=None
        self.monitor=TCPMonitor();self.transaction=0;self.last_response_tick=None

    @property
    def connected(self):
        return self.writer is not None and not self.writer.is_closing() and not self.reader.at_eof()

    async def _open(self):
        self.reader,self.writer=await asyncio.open_connection(self.host,self.port)
        self.monitor.record("EVENT",message="TCP connected")

    async def close(self):
        async with self.lock:await self._close()

    async def _close(self):
        writer=self.writer
        self.reader=self.writer=None;self.last_response_tick=None
        if writer:
            self.monitor.record("EVENT",message="TCP closed")
            writer.close()
            try:await asyncio.wait_for(writer.wait_closed(),self.timeout)
            except (OSError,TimeoutError):pass

    async def connect(self):
        """Open a TCP socket without sending any PLC read/write command."""
        async with self.lock:
            if self.connected:return
            await self._close()
            try:
                await asyncio.wait_for(self._open(),self.timeout)
            except BaseException as exc:
                if not isinstance(exc,asyncio.CancelledError):self.monitor.record("ERROR",message=type(exc).__name__+": "+str(exc))
                await self._close()
                raise

    async def _exchange(self,packet,expected):
        async with self.lock:
            self.transaction+=1;tid=self.transaction
            start=monotonic();received=b"";rx_recorded=False
            command=struct.unpack_from("<H",packet,11)[0]
            if command==0x1401:
                if not self.allow_write:raise PermissionError("SLMP writes disabled")
                if self.physical and not self.connected:
                    self.allow_write=False
                    raise ConnectionError("Physical write requires an existing healthy TCP connection")
            device=next(d for d,code in CODES.items() if code==packet[18])
            offset=int.from_bytes(packet[15:18],"little")
            count=struct.unpack_from("<H",packet,19)[0]
            description=("Read " if command==0x0401 else "Write ")+f"{format_device_address(device,offset)} [{count}]"
            try:
                async with asyncio.timeout(self.timeout):
                    if not self.connected:
                        await self._close();await self._open()
                    self.writer.write(packet)
                    self.monitor.record("TX",packet,message=description,transaction=tid)
                    await self.writer.drain()
                    header=await self.reader.readexactly(9)
                    received=header
                    if header[:7]!=b"\xD0\x00"+ROUTE:
                        raise ValueError("Invalid SLMP response header")
                    n=struct.unpack_from("<H",header,7)[0]
                    if not 2<=n<=4096:raise ValueError("Invalid response length")
                    body=await self.reader.readexactly(n)
                    code=struct.unpack_from("<H",body)[0]
                    received+=body
                    self.monitor.record("RX",received,message=description,transaction=tid,end_code=f"0x{code:04X}",elapsed_ms=round((monotonic()-start)*1000,3))
                    rx_recorded=True
                    if code:
                        # A well-formed negative response confirms the PLC is reachable.
                        self.last_response_tick=monotonic()
                        raise SLMPError(code)
                    if n!=expected+2:raise ValueError("Unexpected SLMP payload length")
                    self.last_response_tick=monotonic()
                    return body[2:]
            except BaseException as exc:
                if not rx_recorded:
                    if isinstance(exc,asyncio.IncompleteReadError):received+=exc.partial
                    if received:self.monitor.record("RX",received,message="Incomplete or invalid response",transaction=tid,elapsed_ms=round((monotonic()-start)*1000,3))
                if not isinstance(exc,asyncio.CancelledError):
                    self.monitor.record("ERROR",message=type(exc).__name__+": "+str(exc),transaction=tid)
                # A complete, valid negative read response is a group error,
                # not a socket failure. Keep the real PLC connection for other groups.
                if not (self.physical and command==0x0401 and isinstance(exc,SLMPError)):
                    await self._close()
                raise

    async def read_block(self,address,count):
        packet=request(address,count)
        device,_=split_read_address(address)
        raw=await self._exchange(packet,2*count if device=="D" else (count+1)//2)
        if device=="D":return struct.unpack(f"<{count}H",raw)
        nibbles=[n for byte in raw for n in (byte>>4,byte&15)]
        if any(n not in (0,1) for n in nibbles) or count%2 and nibbles[-1]!=0:
            await self.close();raise ValueError("Invalid SLMP bit response")
        return tuple(bool(n) for n in nibbles[:count])

    async def write_block(self,address,payload):
        if not self.allow_write:raise PermissionError("SLMP writes disabled")
        await self._exchange(request(address,len(payload),payload),0)

    async def read_words(self,address,count):
        if not address.startswith("D"):raise ValueError("D word block required")
        return await self.read_block(address,count)
