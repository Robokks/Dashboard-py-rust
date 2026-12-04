import pytest
from desktop.plc_engineering import DEFAULT,save_connection,load_connection,export_plc_map,import_plc_map
from desktop.sim_plc import demo_map,SimPLC
from copy import deepcopy

def test_connection_settings_persistence(tmp_path):
    value=deepcopy(DEFAULT);value["slmp"]["ip"]="192.168.1.10";value["slmp"]["port"]=5001
    path=tmp_path/"connection.json"
    assert save_connection(path,value)==load_connection(path)==value
    value["s7"]["port"]=0
    with pytest.raises(ValueError):save_connection(path,value)

def test_plc_workbook_round_trip():
    mapping=demo_map({"overview_io":{"DI":["LH SERVO HOME"],"DO":["POSITION LOCK"]}})
    restored=import_plc_map(export_plc_map(mapping))
    assert restored["blocks"]==mapping["blocks"]
    assert sorted(restored["rows"],key=lambda r:(r["sheet"],r["name"]))==sorted(mapping["rows"],key=lambda r:(r["sheet"],r["name"]))

def test_digital_simulation_isolated():
    p=SimPLC(demo_map({"overview_io":{"DI":["LH SERVO HOME"],"DO":["POSITION LOCK"]}}))
    raw={"connected":True,"telegram_words":[0]*200,"fault_words":[65535]*50}
    p.set_digital({"group":"DI","name":"LH SERVO HOME","value":True})
    p.set_digital({"group":"DO","name":"POSITION LOCK","value":False})
    p.decode(raw)
    assert p.digital_cache["DI"][0]["value"] is True
    assert p.digital_cache["DO"][0]["value"] is False
    assert not p.memory and raw["telegram_words"]==[0]*200
    p.set_digital({"reset":True});p.decode(raw)
    assert p.digital_cache["DI"][0]["quality"]=="unavailable"
