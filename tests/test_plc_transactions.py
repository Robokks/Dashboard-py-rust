import asyncio
import pytest
from desktop.plc_transactions import plan_writes, write_verified, WordReadGroups

def field(name,address,kind,count=1,**kwargs):
    return dict(name=name,address=address,type=kind,count=count,**kwargs)

def test_download_merges_adjacent_and_preserves_gaps():
    fields=[field("a","D100","real32",2),field("b","D104","int16",2),
            field("c","D110","int16"),field("en","M20","boolean",3)]
    blocks=plan_writes(fields,{"a":[1.,2.],"b":[-1,5],"c":7,"en":[True,False,True]})
    assert [(b.address,len(b.payload)) for b in blocks]==[("D100",6),("D110",1),("M20",3)]
    assert blocks[0].payload[-2:]==(65535,5)

def test_string_and_ack_are_individual_events():
    serial=field("serial","D980","string",20,encoding="ascii",byte_order="low_first")
    block,=plan_writes([serial],{"serial":"AB123"},event=True)
    assert len(block.payload)==10 and block.payload[0]==0x4241 and block.payload[-1]==0
    reset,=plan_writes([field("reset","M850","boolean")],{"reset":True},event=True)
    assert reset.payload==(True,)
    ack,=plan_writes([field("ack","D10","real32")],{"ack":6},event=True)
    assert len(ack.payload)==2
    with pytest.raises(ValueError):
        plan_writes([serial],{"serial":"x"*21},event=True)
    with pytest.raises(ValueError):
        plan_writes([field("a","D1","int16"),field("b","D2","int16")],{"a":1,"b":2},event=True)

def test_invalid_or_overlapping_fields_rejected():
    with pytest.raises(ValueError):
        plan_writes([field("a","D1","real32"),field("b","D2","int16")],{"a":1,"b":2})
    with pytest.raises(ValueError):
        plan_writes([field("a","D1","real32")],{"a":float("nan")})
    with pytest.raises(ValueError):
        plan_writes([field("a","M1","boolean")],{"a":1})
    with pytest.raises(ValueError):
        plan_writes([field("a","D1","int16")],{"a":32768})

def test_write_readback_and_fail_stop():
    blocks=plan_writes([field("a","D1","int16",2),field("b","D5","int16")],{"a":[2,3],"b":5})
    calls=[]
    memory={}
    async def write(address,payload):
        calls.append(("write",address))
        memory[address]=payload
    async def read(address,count):
        calls.append(("read",address))
        return memory[address]
    asyncio.run(write_verified(blocks,write,read))
    assert calls==[("write","D1"),("read","D1"),("write","D5"),("read","D5")]
    calls.clear()
    async def bad_read(address,count):
        return [0]*count
    with pytest.raises(RuntimeError):
        asyncio.run(write_verified(blocks,write,bad_read))
    assert calls==[("write","D1")]

def test_report_and_pc_read_groups_use_blocks():
    def config(start,count,name):
        return {"start":start,"count":count,"word_order":"low_first","fields":[{"name":name,"address":start,"type":"int16","count":count}]}
    groups=WordReadGroups({"report":[config("D100",4,"result")],"pc_read":[config("D20",3,"status"),config("D50",2,"other")]})
    calls=[]
    async def read(start,count):
        calls.append((start,count))
        return list(range(count))
    assert asyncio.run(groups.read("report",read))=={"result":[0,1,2,3]}
    assert asyncio.run(groups.read("pc_read",read))=={"status":[0,1,2],"other":[0,1]}
    assert calls==[("D100",4),("D20",3),("D50",2)]
