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
    m["rows"][-1]["address"]="D1600"
    with pytest.raises(ValueError):SimPLC(m)
    m=demo_map({})
    m["blocks"]["fault"]["array_address"]="D1500[49]"
    m["rows"][0]["count"]=49
    with pytest.raises(ValueError,match="complete"):SimPLC(m)
