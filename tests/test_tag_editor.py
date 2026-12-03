from desktop.tag_editor import MappingDraft, default_map, validate_map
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
    row={"sheet":"Telegram","name":"position","address":"D1799","type":"real32","count":1,"source":""}
    value["rows"].append(row)
    with pytest.raises(ValueError,match="outside block"):validate_map(value)
    row["address"]="D1600"
    assert validate_map(value)==value
    value["rows"].append({**row,"name":"duplicate_address"})
    with pytest.raises(ValueError,match="overlaps"):validate_map(value)

def test_invalid_address_and_type():
    value=default_map({})
    value["rows"].append({"sheet":"Calibration","name":"invalid","address":"M100","type":"real32","count":1,"source":""})
    with pytest.raises(ValueError,match="Boolean"):validate_map(value)
