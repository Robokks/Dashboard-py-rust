import struct
import pytest
from desktop.configuration.dtlg_setup import decode,selected,mapped_values,issues
from desktop.configuration.download_sources import retrieve
from desktop.plc.plc_transactions import plan_writes

# Type descriptors only, from the qualified schema. Synthetic record values.
PREFIX=bytes.fromhex("44544c470800800500000001000003820000002500104030ffffffff06537472696e6700001c40400001ffffffff00000f504152414d45544552204e414d4553000e4021096f6b5f6e6f74204f6b001240400001ffffffff0002044441544100001c40500002000100031153797374656d2053657475702d426f6f6c000e400a096f6b5f6e6f74204f6b001240400001ffffffff0005044441544100001c40500002000100061053797374656d2053657475702d496e7400000e4009096f6b5f6e6f74204f6b001240400001ffffffff0008044441544100001c40500002000100091153797374656d2053657475702d5265616c000e4007096f6b5f6e6f74204f6b001240400001ffffffff000b044441544100001c405000020001000c1153797374656d2053657475702d44696e74001240400001ffffffff000005554e495453001040400001ffffffff0008024f4300001040400001ffffffff0008034d494e001040400001ffffffff0005034d4158001440400001ffffffff0005062044454c415900000e4005096f6b5f6e6f74204f6b001240400001ffffffff0013044f43203200004640400002ffffffffffffffff0002342020202020204f432020202020202020202020202020202020204d494e20202020202020202020202020202020204d415820202000001240400001ffffffff0008054d494e2032001240400001ffffffff0005054d41582032001640400001ffffffff0005082044454c4159203200001240400001ffffffff0013044f43203300004840400002ffffffffffffffff0002362020202020204f432020202020202020202020202020202020204d494e20202020202020202020202020202020204d4158202020203200002e4050000d0001000e000f001000110012001400150016001700180019001a0c4661756c74204c696d69747300001040400001ffffffff0013024f430000244050000400010012001c0015144469676974616c5f4661756c74204c696d69747300001c4050000400010010001100170d4d696e5f4d61782056616c7565001040400001ffffffff0000034d494e001240210d4641554c5420434845434b2040001640500002001f00200b53797374656d5f42697473000e4006084c616e676175676500001c405000010022124c616e67756167652053656c656374696f6e00001e4050000900040007000a000d001b001d001e002100230444617461000001002400000582")
def arr(fmt,values=()):
    return struct.pack(">I",len(values))+b"".join(struct.pack(">"+fmt,v) for v in values)
def names(*values):
    return struct.pack(">I",len(values))+b"".join(struct.pack(">I",len(s))+s.encode() for s in values)
def record(bad=False):
    data=PREFIX.ljust(1410,b"\0")
    data+=names("Bypass","Mode")+arr("B",[0,1])
    data+=names("Integer","Spare")+arr("d",[10,2])
    data+=names("Delay","Spare")+arr("f",[12,1.5])
    data+=names()+arr("I",[123])
    data+=names("Load1","Load2")+names()+arr("f")+arr("f",[1,0,0])+arr("d",[0 if bad else 5,2])+arr("d",[0,0,2])+arr("B")+bytes(8)+arr("f")+arr("d")+arr("d")+arr("B")+bytes(8)
    data+=names()+arr("d")+arr("B")+bytes(8)
    data+=names()+arr("f")+arr("d")+arr("d")
    data+=names()+bytes(1)+bytes(2)
    return data
def test_binary_schema_and_six_arrays(tmp_path):
    raw=record()
    assert decode(raw)["System Setup-Dint"]["DATA"]==[123]
    arrays=selected(raw)
    assert set(arrays)=={"misc_bool","misc_real","misc_int","fault_min","fault_max","fault_delay"}
    assert len(arrays["fault_min"])==3 and len(arrays["fault_max"])==2
    assert not issues(arrays)
    fields=[{"sheet":sheet,"name":key,"source":key,"type":kind,"address":addr,"count":len(arrays[key])}
            for sheet,key,kind,addr in [("SystemSetup","misc_bool","boolean","M100"),("SystemSetup","misc_int","int16","D1000"),("SystemSetup","misc_real","real32","D1010"),("TripLimits","fault_min","real32","D1100"),("TripLimits","fault_max","real32","D1110"),("TripLimits","fault_delay","real32","D1120")]]
    mapping={"rows":fields}
    expected=mapped_values(arrays,mapping)
    assert expected["setup"]["misc_int"]==[10,2]
    assert expected["trip_limits"]["fault_max"]==[5,2]
    for group,sheet in [("setup","SystemSetup"),("trip_limits","TripLimits")]:
        assert plan_writes([r for r in fields if r["sheet"]==sheet],expected[group])
    path=tmp_path/"data";path.write_bytes(raw)
    assert retrieve({},{"setup_trip":str(path)},["setup","trip_limits"],mapping)==expected
    padded=mapped_values(arrays,{"rows":[*fields[:-1],{**fields[-1],"count":10}]})
    assert padded["trip_limits"]["fault_delay"]==[0,0,2]+[0]*7
    assert padded["trip_limits"].padded=={"fault_delay":3}
    with pytest.raises(ValueError,match="differs"):mapped_values(arrays,{"rows":[*fields[:-1],{**fields[-1],"count":2}]})
    with pytest.raises(ValueError,match="exceeds MAX"):mapped_values(selected(record(True)),mapping)
    for invalid in (raw[:-1],raw+b"x",raw[:25]+b"\0"+raw[26:]):
        with pytest.raises(ValueError):decode(invalid)


def test_named_available_dtlg_values_and_missing_fields(tmp_path):
    arrays=selected(record())
    arrays["misc_bool"][0]["name"]="PLC PC Communication Bypass"
    fields=[
        {"sheet":"SystemSetup","name":"PLC PC Communication Bypass","source":"PLC PC Communication Bypass","type":"boolean","address":"M400","count":1},
        {"sheet":"SystemSetup","name":"Missing","source":"Missing","type":"int16","address":"D400","count":1},
        {"sheet":"SystemSetup","name":"Delay","source":"Delay","type":"real32","address":"D450","count":1},
        {"sheet":"TripLimits","name":"Load1 - Low Limit","source":"Load1 - Low Limit","type":"real32","address":"D500","count":1},
        {"sheet":"TripLimits","name":"Load2 - High Limit","source":"Load2 - High Limit","type":"real32","address":"D502","count":1},
        {"sheet":"TripLimits","name":"Load1 - Fault Enable","source":"Load1 - Fault Enable","type":"real32","address":"D504","count":1}]
    result=mapped_values(arrays,{"rows":fields})
    assert result["setup"]=={"PLC PC Communication Bypass":False,"Delay":12.}
    assert "Missing" in result["setup"].skipped
    assert result["trip_limits"]=={"Load1 - Low Limit":1.,"Load2 - High Limit":2.}
    assert "Load1 - Fault Enable" in result["trip_limits"].skipped
    arrays["fault_max"][0]["value"]=0.
    assert mapped_values(arrays,{"rows":fields},groups=("setup",))["setup"]==result["setup"]
    with pytest.raises(ValueError,match="exceeds MAX"):mapped_values(arrays,{"rows":fields})
    arrays["misc_bool"][0]["value"]=True
    with pytest.raises(ValueError,match="bypass"):mapped_values(arrays,{"rows":fields},groups=("setup",))


def test_named_dtlg_write_skips_missing_and_verifies_available():
    import asyncio
    from desktop.plc.real_slmp import RealPLC
    from desktop.plc.configuration_readback import compare
    fields=[
        {"sheet":"SystemSetup","name":"Integer","source":"Integer","type":"int16","address":"D400","count":1},
        {"sheet":"SystemSetup","name":"Unknown","source":"Unknown","type":"int16","address":"D401","count":1},
        {"sheet":"SystemSetup","name":"Delay","source":"Delay","type":"real32","address":"D450","count":1}]
    mapping={"rows":fields,"blocks":{}}
    plc=RealPLC(mapping)
    result=mapped_values(selected(record()),mapping,groups=("setup",))
    receipts=asyncio.run(plc.download(result,["setup"]))
    assert all(r["verified"] for r in receipts if r["status"]!="skipped")
    assert [r["address"] for r in receipts if r["status"]=="skipped"]==["D401"]
    assert ("D",401) not in plc.memory
    async def read(addr,count):return tuple(plc.memory[(addr[0],int(addr[1:])+i)] for i in range(count))
    report=asyncio.run(compare(plc,result,["setup"],read))
    assert report["matched"]==2
    assert next(r for r in report["rows"] if r["name"]=="Unknown")["skipped"]

def test_full_arrays_zero_filled_and_readback():
    import asyncio
    from desktop.plc.configuration_readback import compare
    from types import SimpleNamespace
    arrays=selected(record())
    fields=[dict(sheet="SystemSetup",name=k,source=k,address=a,type=t,count=50)
            for k,a,t in [("misc_bool","M400","boolean"),("misc_int","D400","int16"),("misc_real","D450","real32")]]
    mapping={"rows":fields}
    recipe=mapped_values(arrays,mapping,groups=("setup",))
    assert recipe["setup"]["misc_bool"]==[False,True]+[False]*48
    assert recipe["setup"]["misc_int"]==[10,2]+[0]*48
    assert recipe["setup"]["misc_real"]==[12,1.5]+[0]*48
    transfers=plan_writes(fields,recipe["setup"])
    assert [(t.address,len(t.payload)) for t in transfers]==[("D400",150),("M400",50)]
    plc=SimpleNamespace(mapping=mapping,prepare=lambda recipe,groups:[("setup",transfers)])
    memory={(t.device,t.start+i):v for t in transfers for i,v in enumerate(t.payload)}
    async def read(addr,count):return tuple(memory[(addr[0],int(addr[1:])+i)] for i in range(count))
    report=asyncio.run(compare(plc,recipe,["setup"],read))
    assert (report["checked"],report["matched"],report["initialized"])==(150,150,144)
    memory["D",549]=1
    report=asyncio.run(compare(plc,recipe,["setup"],read))
    assert report["mismatched"]==1
    assert any(r["initialized"] and not r["match"] for r in report["rows"])
