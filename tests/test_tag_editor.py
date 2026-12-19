from desktop.tag_editor import MappingDraft, default_map, validate_map, compile_map, parse_array, migrate
import pytest

def test_draft_persistence(tmp_path):
    path=tmp_path/"slmp-map-draft.json"
    d=MappingDraft(path,{})
    value=d.load()
    value["rows"].append({"sheet":"Calibration","name":"M_SENSITIVITY","address":"D2000","type":"real32","count":48,"source":"m"})
    assert d.save(value)==value
    assert MappingDraft(path,{}).load()==value
    assert not (tmp_path/"slmp-map-draft.tmp").exists()

def test_fault_and_telegram_block_validation(tmp_path):
    value=default_map({})
    value["rows"][0]["count"]=49
    with pytest.raises(ValueError,match="complete signed array"):validate_map(value)
    value=default_map({})
    row={"sheet":"Telegram","name":"position","index":199,"type":"real32","count":1,"source":""}
    value["rows"].append(row)
    with pytest.raises(ValueError,match="outside block"):validate_map(value)
    row["index"]=0
    assert validate_map(value)==value
    value["rows"].append({**row,"name":"duplicate_address"})
    with pytest.raises(ValueError,match="overlaps"):validate_map(value)

def test_invalid_address_and_type():
    value=default_map({})
    value["rows"].append({"sheet":"Calibration","name":"invalid","address":"M100","type":"real32","count":1,"source":""})
    with pytest.raises(ValueError,match="Boolean"):validate_map(value)

def test_single_array_input_and_local_indexes():
    import asyncio
    import struct
    value=default_map({})
    value["blocks"]["telegram"]["array_address"]="D1600[20]"
    value["rows"].append({"sheet":"Telegram","name":"position","index":2,"type":"real32","count":1,"source":"position"})
    plan=compile_map(value)
    calls=[]
    async def read(start,count):
        calls.append((start,count))
        if start=="D1600":
            data=[0]*count
            data[2:4]=struct.unpack("<HH",struct.pack("<f",12.5))
            return data
        return [65535]*count
    assert asyncio.run(plan.read(read))["position"]==12.5
    assert calls==[("D1600",20),("D1500",50)]
    assert parse_array("D1600[20]")==("D1600",20)
    for bad in ("D1600","D1600[0]","D1600[961]","D1600[-1]"):
        with pytest.raises(ValueError):parse_array(bad)

def test_migrate_legacy_address():
    old={"blocks":{"telegram":{"start":"D1600","count":20,"word_order":"low_first"}},"rows":[{"sheet":"Telegram","address":"D1604"}]}
    result=migrate(old)
    assert result["blocks"]["telegram"]["array_address"]=="D1600[20]"
    assert result["rows"][0]["index"]==4
    assert "address" not in result["rows"][0]
