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


def test_readback_receipts_exact_mismatch_and_unattempted():
    from desktop.plc_transactions import Transfer
    blocks=[Transfer("D",100,(10,20)),Transfer("D",200,(30,40)),Transfer("M",20,(True,))]
    receipts=[{"status":"not_sent","verified":False} for _ in blocks]
    calls=[]
    async def write(addr,payload):calls.append(("write",addr))
    async def read(addr,count):
        calls.append(("read",addr))
        return (10,20) if addr=="D100" else (30,41)
    with pytest.raises(RuntimeError,match="D200"):
        asyncio.run(write_verified(blocks,write,read,receipts=receipts))
    assert receipts[0]["verified"] and receipts[0]["matched_count"]==2
    assert receipts[1]["status"]=="mismatch" and receipts[1]["mismatches"]==[{"address":"D201","expected":40,"actual":41}]
    assert receipts[2]["status"]=="not_sent"
    assert calls==[("write","D100"),("read","D100"),("write","D200"),("read","D200")]

def test_readback_timeout_receipt():
    from desktop.plc_transactions import Transfer
    async def write(addr,payload):pass
    async def read(addr,count):raise TimeoutError()
    receipts=[{"status":"not_sent","verified":False}]
    with pytest.raises(TimeoutError):
        asyncio.run(write_verified([Transfer("D",10,(1,))],write,read,receipts=receipts))
    assert receipts[0]["status"]=="readback_failed" and not receipts[0]["verified"]
