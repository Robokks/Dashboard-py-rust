import struct
from types import SimpleNamespace
import pytest
from desktop.io_diagnostics import IODiagnostics,validate

def channel(group,address,kind,scale=1,offset=0):
    return {"group":group,"name":group,"address":address,"type":kind,"scale":scale,"offset":offset,"unit":"","word_order":"low_first"}

def test_cached_values_and_missing_output(tmp_path):
    io=IODiagnostics(tmp_path/"io.json",None,{"tags":[]})
    rows=[channel("DI","D1630","boolean"),channel("DO","M250","boolean"),
          channel("AI","D1600","real32",2,1),channel("AO","D3000","real32")]
    io.save(rows)
    words=[0]*200
    words[:2]=struct.unpack("<HH",struct.pack("<f",12.5))
    words[30]=1
    plc=SimpleNamespace(memory={("M",250):False})
    state=io.read(plc,{"telegram_words":words},True)
    assert state["DI"][0]["value"] is True
    assert state["DO"][0]["value"] is False
    assert state["AI"][0]["value"]==26
    assert state["AI"][0]["raw"]==words[:2]
    assert state["AO"][0]["quality"]=="unavailable"
    assert state["AO"][0]["value"] is None
    assert all(r["quality"]=="stale" and r["value"] is None for rs in io.read(plc,{},False).values() for r in rs)
    assert IODiagnostics(tmp_path/"io.json",None,{"tags":[]}).mapping(plc)==rows

def test_invalid_input_and_duplicate():
    with pytest.raises(ValueError):validate([channel("AI","D1799","real32")])
    with pytest.raises(ValueError):validate([channel("DO","D250","boolean")])
    row=channel("DI","D1630","boolean")
    with pytest.raises(ValueError):validate([row,row])
