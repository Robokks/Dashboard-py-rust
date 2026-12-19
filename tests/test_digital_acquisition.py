import asyncio
from types import SimpleNamespace
import pytest
from desktop.tag_editor import default_map, compile_map, validate_map
from desktop.digital_acquisition import DigitalReadPlan
from desktop.io_diagnostics import IODiagnostics

def row(group,name,addr):
    return dict(sheet=group,name=name,address=addr,type="boolean",count=1,source="")

def test_read_cycle_reuses_telegram_words_and_batches_bits():
    mapping = default_map({})
    mapping["rows"] += [row("DI","Home","D1600.3"),row("DO","Command","M100"),
                        row("DO","Other","M101"),row("DI","Flag","D1601")]
    calls = []
    async def read_block(addr,count):
        calls.append((addr,count))
        if addr=="D1600": return [8,1]+[0]*(count-2)
        if addr=="D1500": return [65535]*count
        if addr=="M100": return [True,False]
        raise AssertionError(addr)
    result=asyncio.run(compile_map(mapping).read_cycle(SimpleNamespace(read_block=read_block)))
    assert calls==[("D1600",200),("D1500",50),("M100",2)]
    assert [r["value"] for r in result["digital_io"]["DI"]]==[True,True]
    assert [r["value"] for r in result["digital_io"]["DO"]]==[True,False]
    assert result["faults"]==[-1]*50

def test_simulator_cache_and_diagnostics_precedence(tmp_path):
    plan=DigitalReadPlan([row("DI","LH SERVO HOME","D1600.0"),row("DO","POSITION LOCK","M100")])
    snapshot={"connected":True,"telegram_words":[1]+[0]*199,"fault_words":[65535]*50}
    cache=plan.simulator_snapshot(snapshot,{})
    io=IODiagnostics(tmp_path/"io.json",None,{"tags":[]})
    io.save([dict(group="DI",name="Legacy",address="D1630",type="boolean",scale=1,offset=0,unit="",word_order="low_first")])
    plc=SimpleNamespace(memory={},digital_cache=cache)
    groups=io.read(plc,snapshot,True)
    assert groups["DI"][0]["name"]=="LH SERVO HOME" and groups["DI"][0]["value"] is True
    assert groups["DO"][0]["quality"]=="unavailable"
    assert io.read(plc,snapshot,False)["DI"][0]["quality"]=="stale"

@pytest.mark.parametrize("addr",["D1600.16","M100.1","Y10","invalid"])
def test_invalid_digital_address(addr):
    mapping=default_map({})
    mapping["rows"].append(row("DI","Home",addr))
    with pytest.raises(ValueError):validate_map(mapping)

def test_invalid_count_and_duplicate_name():
    mapping=default_map({})
    mapping["rows"].append({**row("DO","Lock","M1"),"count":2})
    with pytest.raises(ValueError):validate_map(mapping)
    mapping["rows"]=[r for r in mapping["rows"] if r["sheet"]!="DO"]+[row("DO","Lock","M1"),row("DO"," lock ","M2")]
    with pytest.raises(ValueError):validate_map(mapping)


def indexed(group, name, index):
    return dict(sheet=group,name=name,index=index,type="boolean",count=1,source="")


def test_complete_digital_arrays_not_individual_reads():
    mapping=default_map({})
    mapping["blocks"].update(di={"array_address":"M100[64]"},do={"array_address":"D2000[4]"})
    mapping["rows"] += [indexed("DI","First",0),indexed("DI","Last",63),indexed("DO","First",0),indexed("DO","Last",63)]
    calls=[]
    async def read(addr,count):
        calls.append((addr,count))
        return {"D1600":[0]*200,"D1500":[65535]*50,"D2000":[1,0,0,32768],"M100":[True]+[False]*63}[addr]
    result=asyncio.run(compile_map(mapping).read_cycle(SimpleNamespace(read_block=read)))
    assert calls==[("D1600",200),("D1500",50),("D2000",4),("M100",64)]
    assert [r["value"] for r in result["digital_io"]["DI"]]==[True,False]
    assert [r["value"] for r in result["digital_io"]["DO"]]==[True,True]
    assert result["digital_io"]["DO"][1]["address"]=="D2003.15"


def test_packed_array_reuses_telegram_and_validates_index(tmp_path):
    from desktop.tag_editor import MappingDraft
    mapping=default_map({})
    mapping["blocks"]["di"]={"array_address":"D1700[4]"}
    mapping["rows"].append(indexed("DI","Home",16))
    draft=MappingDraft(tmp_path/"map.json",{})
    assert draft.save(mapping)==draft.load()==mapping
    plan=compile_map(mapping).digital
    assert plan.blocks({("D",i):0 for i in range(1600,1800)})==[]
    raw=[0]*200;raw[101]=1
    assert plan.simulator_snapshot({"connected":True,"telegram_words":raw}, {})["DI"][0]["value"] is True
    mapping["rows"][-1]["index"]=64
    with pytest.raises(ValueError,match="index"):validate_map(mapping)

@pytest.mark.parametrize("group,dev",[("DI","X"),("DO","Y")])
def test_physical_hex_arrays_and_legacy_addresses(group,dev):
    plan=DigitalReadPlan([indexed(group,"First",0),indexed(group,"Boundary",1),indexed(group,"Last",17)],
                         {group:{"array_address":dev+"F[18]"}})
    calls=[]
    async def read(addr,count):
        calls.append((addr,count))
        return [True]+[False]*16+[True]
    result=asyncio.run(plan.read(read))
    assert calls==[(dev+"F",18)]
    assert [r["address"] for r in result[group]]==[dev+"F",dev+"10",dev+"20"]
    assert [r["value"] for r in result[group]]==[True,False,True]
    legacy=DigitalReadPlan([row(group,"A",dev+"F"),row(group,"B",dev+"10")])
    assert legacy.blocks({})==[(dev,15,2)]
    assert legacy.simulator_snapshot({"connected":True},{},{(dev,15,None):True})[group][0]["value"] is True

@pytest.mark.parametrize("addr",["XG","X1000000","X0.1","D1A","M1A","Y0"])
def test_reject_bad_di_address(addr):
    with pytest.raises(ValueError):
        DigitalReadPlan([row("DI","Bad",addr)])
