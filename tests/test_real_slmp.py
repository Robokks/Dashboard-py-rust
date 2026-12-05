import asyncio
from copy import deepcopy
from types import SimpleNamespace
import pytest
from desktop.real_slmp import RealPLC,RealTransport
from desktop.plc_engineering import DEFAULT,validate_connection
from desktop.slmp import SLMP3E
from desktop.tag_editor import default_map

def test_real_mode_is_explicit_and_starts_read_only():
    cfg=deepcopy(DEFAULT);cfg["engine"]="real_slmp";cfg["slmp"]["ip"]="192.168.1.10"
    assert validate_connection(cfg)==cfg
    with pytest.raises(ValueError):SLMP3E("192.168.1.10",5000)
    t=RealTransport("192.168.1.10",5000,1)
    assert not t.client.allow_write
    with pytest.raises(PermissionError):asyncio.run(t.client.write_block("D5000",(0,)))
    cfg["slmp"]["ip"]="127.0.0.1"
    with pytest.raises(ValueError):validate_connection(cfg)

def test_real_read_uses_configured_blocks_not_demo_addresses():
    m=default_map({})
    m["blocks"]["telegram"]["array_address"]="D4000[4]"
    m["blocks"]["fault"]["array_address"]="D4500[2]"
    m["rows"]=[dict(sheet="Fault",name="faults",index=0,type="int16",count=2,source="faults"),dict(sheet="Telegram",name="Step number",index=0,type="uint16",count=1,source="step")]
    m["blocks"]["di"]={"array_address":"M800[4]"}
    m["rows"].append(dict(sheet="DI",name="Home",index=2,type="boolean",count=1,source=""))
    plc=RealPLC(m);t=RealTransport("192.168.1.10",5000,1);calls=[]
    async def read(addr,count):
        calls.append((addr,count))
        return {"D4000":[12,0,0,0],"D4500":[65535,205],"M800":[False,False,True,False]}[addr]
    t.client=SimpleNamespace(read_block=read)
    result=asyncio.run(t.exchange({"action":"poll"},plc))
    assert calls==[("D4000",4),("D4500",2),("M800",4)]
    assert result["step"]==12 and result["faults"]==[-1,205]
    assert result["io"]["DI"][0]["value"] is True
    assert plc.commissioning_errors()
    m["rows"].append(dict(sheet="PCWrite",name="Bad",address="D4000",type="uint16",count=1,source="pc_heartbeat"))
    with pytest.raises(ValueError,match="overlaps"):RealPLC(m)


def test_real_tcp_without_map_never_reads_or_writes():
    plc=RealPLC({"blocks":{},"rows":[]});t=RealTransport("192.168.5.1",5015,1);calls=[]
    async def connect():calls.append("connect")
    async def unexpected(*args):raise AssertionError("No address configured")
    t.client=SimpleNamespace(connect=connect,read_block=unexpected,allow_write=False)
    result=asyncio.run(t.exchange({"action":"poll"},plc))
    assert calls==["connect"] and result["tcp_connected"] and not result["data_available"]
    assert not result["faults_available"] and result["sequence_on"] is None
    assert plc.commissioning_errors()

def test_partial_real_map_reads_only_configured_telegram():
    m={"blocks":{"telegram":{"array_address":"D4000[2]","word_order":"low_first"}},"rows":[dict(sheet="Telegram",name="Step",index=0,type="uint16",count=1,source="step")]}
    plc=RealPLC(m);t=RealTransport("192.168.5.1",5015,1);calls=[]
    async def read(addr,count):calls.append((addr,count));return (12,0)
    t.client=SimpleNamespace(read_block=read,allow_write=False)
    result=asyncio.run(t.exchange({"action":"poll"},plc))
    assert calls==[("D4000",2)] and result["step"]==12 and result["data_available"]
    assert not result["faults_available"] and plc.commissioning_errors()
