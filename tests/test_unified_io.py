import asyncio
import struct
from types import SimpleNamespace
from desktop.tag_editor import default_map,compile_map
from desktop.sim_plc import SimPLC,demo_map
from desktop.io_diagnostics import IODiagnostics
from desktop.plc_engineering import export_plc_map,import_plc_map

def test_analog_arrays_reuse_telegram_words_and_group_reads():
    m=default_map({})
    m["blocks"].update(ai={"array_address":"D1600[8]","word_order":"low_first"},ao={"array_address":"D2000[8]","word_order":"low_first"})
    for group in ("AI","AO"):
        m["rows"].append(dict(sheet=group,name=group,index=2,type="real32",count=1,source=""))
    calls=[]
    async def read(addr,count):
        calls.append((addr,count))
        words=[0]*count
        if addr=="D1500":return [65535]*count
        words[2:4]=struct.unpack("<HH",struct.pack("<f",12.5))
        return words
    result=asyncio.run(compile_map(m).read_cycle(SimpleNamespace(read_block=read)))
    assert calls==[("D1600",200),("D1500",50),("D2000",8)]
    assert result["io"]["AI"][0]["value"]==12.5
    assert result["io"]["AO"][0]["value"]==12.5
    assert import_plc_map(export_plc_map(m))["blocks"]==m["blocks"]

def test_same_analog_cache_in_telegram_and_diagnostics(tmp_path):
    m=demo_map({})
    m["rows"].append(dict(sheet="AI",name="Load",address="D1600",type="real32",count=1,source=""))
    p=SimPLC(m)
    words=[0]*200
    words[:2]=struct.unpack("<HH",struct.pack("<f",25.5))
    s=p.decode({"connected":True,"telegram_words":words,"fault_words":[65535]*50})
    io=IODiagnostics(tmp_path/"io.json",p,{"tags":[]})
    assert s["io"]["AI"]==io.read(p,s,True)["AI"]
    assert io.read(p,s,False)["AI"][0]["quality"]=="stale"
