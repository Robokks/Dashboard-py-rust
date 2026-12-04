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
