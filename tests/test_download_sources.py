import asyncio
import json
import pytest
from desktop.download_sources import retrieve,save_sources,load_sources
from desktop.sim_plc import SimPLC,demo_map

def test_source_retrieval_and_invalid_file(tmp_path):
    source=tmp_path/"calibration.json";source.write_text(json.dumps([1.5,-2.5]))
    paths={"DEMO":{"calibration":str(source)}}
    config=tmp_path/"paths.json"
    assert save_sources(config,paths,{"DEMO":{}})==load_sources(config,{"DEMO":{}})
    p=SimPLC(demo_map({}))
    recipe=retrieve({"calibration":[0,0]},paths["DEMO"],["calibration"])
    assert recipe["calibration"]==[1.5,-2.5]
    assert asyncio.run(p.download(recipe,["calibration"]))[0]["verified"]
    source.unlink()
    with pytest.raises(ValueError,match="cannot retrieve"):retrieve(recipe,paths["DEMO"],["calibration"])

def test_write_guard_and_heartbeat():
    p=SimPLC(demo_map({}))
    def blocked():raise ValueError("read unhealthy")
    p.write_guard=blocked
    with pytest.raises(ValueError,match="read unhealthy"):asyncio.run(p.heartbeat(1000))
    assert not p.memory
    p.write_guard=lambda:None
    assert asyncio.run(p.heartbeat(1000))
    assert p.memory["D",2567] == 1000
    assert asyncio.run(p.heartbeat(0))
    assert p.memory["D",2567] == 0


def test_heartbeat_counter_wrap():
    from desktop.sim_plc import next_heartbeat
    value=None; sequence=[]
    for _ in range(1002):
        value=next_heartbeat(value);sequence.append(value)
    assert sequence==list(range(1001))+[0]


def test_combined_csv_sources_and_profile_catalog(tmp_path):
    from desktop.recipe_profiles import catalog,merge,export_csv,import_csv
    from desktop.settings import DEFAULTS
    p=SimPLC(demo_map({}))
    old=DEFAULTS["recipes"]
    bindings={"profile":{"type":"int32","count":2}}
    data=catalog(old,bindings)
    data["profiles"].append({"name":"NEW","parameters":[{"name":"profile","value":"[1200,300]"}]})
    updated=merge(old,data["profiles"],bindings,{}, {})
    assert updated["DEMO"]==old["DEMO"]
    assert import_csv(export_csv(data["profiles"]))==data["profiles"]
    combined=tmp_path/"combined.csv"
    combined.write_text('source,value_json\nsetup,"[4,5]"\ntrip_limits,"{""minimum"":[0,0],""maximum"":[10,10],""enabled"":[true,true]}"\n')
    paths={"NEW":{"setup_trip":str(combined)}}
    source_config=tmp_path/"download-sources.json"
    save_sources(source_config,paths,updated)
    assert source_config.with_suffix(".csv").exists()
    assert load_sources(source_config,updated)==paths
    resolved=retrieve(updated["NEW"],paths["NEW"],["setup","trip_limits","profile"])
    assert resolved["setup"]==[4,5]
    receipts=asyncio.run(p.download(resolved,["setup","trip_limits","profile"]))
    assert all(r["verified"] for r in receipts)
    assert {r["group"] for r in receipts}=={"setup","trip_limits","profile"}
    with pytest.raises(ValueError,match="barcode"):merge(old,[data["profiles"][1]],bindings,{"PART":"DEMO"}, {})
    combined.write_text("source,value_json\nsetup,123\n")
    with pytest.raises(ValueError,match="combined"):retrieve(updated["NEW"],paths["NEW"],["setup","trip_limits"])
