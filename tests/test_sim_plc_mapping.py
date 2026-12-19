import asyncio
import struct
import pytest
from desktop.sim_plc import SimPLC,demo_map

def test_array_application_and_all_fault_slots():
    m=demo_map({})
    m["blocks"]["telegram"]["array_address"]="D1600[20]"
    m["rows"].append({"sheet":"Telegram","name":"position","index":2,"type":"real32","count":1,"source":"position"})
    p=SimPLC(m)
    raw=[0]*200;raw[2:4]=struct.unpack("<HH",struct.pack("<f",12.5))
    result=p.decode({"telegram_words":raw,"fault_words":[65535]*49+[205]})
    assert result["position"]==12.5 and result["faults"]==[-1]*49+[205]
    m["rows"][-1]["name"]="pc_command"
    with pytest.raises(ValueError,match="reserved"):SimPLC(m)

def test_grouped_write_atomicity_and_report():
    m=demo_map({})
    m["rows"].append({"sheet":"Report","name":"cal","address":"D2200","type":"real32","count":2,"source":""})
    p=SimPLC(m)
    recipe={"profile":[1000,200],"setup":[1,2],"calibration":[1.5,-2.5],
            "trip_limits":{"minimum":[0.,0.],"maximum":[100.,100.],"enabled":[True,False]}}
    receipts=asyncio.run(p.download(recipe,list(recipe)))
    assert [(r["address"],r["count"]) for r in receipts]==[("D2000",4),("D2100",4),("D2200",4),("D2300",8),("M200",2)]
    assert all(r["verified"] for r in receipts)
    assert p.report({})=={"cal":[1.5,-2.5]}
    old=p.memory.copy()
    recipe["trip_limits"]["enabled"]=[True,1]
    with pytest.raises(ValueError):
        asyncio.run(p.download(recipe,["profile","trip_limits"]))
    assert p.memory==old

def test_reject_unsafe_mapping():
    m=demo_map({})
    next(r for r in m["rows"] if r["sheet"]=="Calibration")["address"]="D1600"
    with pytest.raises(ValueError):SimPLC(m)
    m=demo_map({})
    m["blocks"]["fault"]["array_address"]="D1500[49]"
    m["rows"][0]["count"]=49
    with pytest.raises(ValueError,match="complete"):SimPLC(m)

def test_events_remain_isolated_and_prevalidated():
    p=SimPLC(demo_map({}))
    receipts=asyncio.run(p.download({"profile":[1000,200]},["profile"],{"serial":"AB123","part":"P","model":"M"}))
    assert [r["address"] for r in receipts]==["D2000","D2400","D2450","D2500"]
    assert p.memory["D",2400]==0x4241
    previous=p.memory.copy()
    with pytest.raises(ValueError):
        asyncio.run(p.download({"profile":[10,20]},["profile"],{"serial":"x"*101}))
    assert p.memory==previous
    ack=asyncio.run(p.events({"pc_ack":6}))
    assert ack==[{"group":"pc_ack","address":"D2566","count":1,"verified":True}]
    assert p.memory["D",2566]==6

def test_default_profile_decodes_raw_signal_and_controls():
    import json
    from pathlib import Path
    profile=json.loads(Path("config/profiles/seal-press-demo.json").read_text())
    p=SimPLC(demo_map(profile))
    raw=[0]*200;raw[20:22]=struct.unpack("<HH",struct.pack("<f",123.5));raw[30]=1;raw[39]=1
    out=p.decode({"telegram_words":raw,"fault_words":[65535]*50,"speed":999.,"sequence_on":True,"connected":True})
    assert out["speed"]==123.5 and out["sequence_on"] is True
    with pytest.raises(ValueError,match="control value mismatch"):
        p.decode({"telegram_words":raw,"fault_words":[65535]*50,"sequence_on":False})


def test_download_partial_failure_retains_receipts_and_inhibits_wire():
    from types import SimpleNamespace
    from desktop.plc_transactions import DownloadVerificationError
    from desktop.plc.sim_plc import demo_map,SimPLC
    plc=SimPLC(demo_map({}))
    writes=[];inhibited=[]
    async def write(addr,values):writes.append((addr,values))
    async def read(addr,count):
        return writes[-1][1] if addr=="D2000" else (0,)*count
    plc.wire=SimpleNamespace(write_block=write,read_block=read)
    plc.wire_failure=lambda:inhibited.append(True)
    with pytest.raises(DownloadVerificationError) as exc:
        asyncio.run(plc.download({"profile":[10,20],"setup":[30,40],"calibration":[1.0,0.0]},["profile","setup","calibration"]))
    assert [r["status"] for r in exc.value.receipts]==["verified","mismatch","not_sent"]
    assert [a for a,_ in writes]==["D2000","D2100"] and inhibited==[True]
    assert plc.last_transfers==exc.value.receipts
