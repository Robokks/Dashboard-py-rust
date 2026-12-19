import pytest
from desktop.recipe_profiles import catalog,merge,revision,export_csv,import_csv
from desktop.settings import DEFAULTS
from desktop.sim_plc import SimPLC,demo_map

def test_catalog_preserves_old_and_adds_named_recipe():
    old=DEFAULTS["recipes"]
    p=SimPLC(demo_map({}))
    bindings={"profile":{"type":"int32","count":2}}
    data=catalog(old,bindings)
    data["profiles"].append({"name":"NEW","parameters":[{"name":"profile","value":"[1200,300]"}]})
    result=merge(old,data["profiles"],bindings,{}, {})
    assert result["DEMO"]==old["DEMO"]
    assert result["NEW"]["profile"]=={"profile":[1200,300]}
    assert p.prepare(result["NEW"],["profile"])[0][1][0].payload==(1200,0,300,0)
    assert result["NEW"]["setup"]=={}
    assert revision(result)!=revision(old)

def test_roundtrip_and_references():
    rows=[{"name":"A","parameters":[{"name":"part","value":'"001"'},{"name":"count","value":"[1,2]"}]}]
    assert import_csv(export_csv(rows))==rows
    with pytest.raises(ValueError,match="barcode"):merge(DEFAULTS["recipes"],rows,{},{"P":"DEMO"}, {})
    with pytest.raises(ValueError,match="Duplicate"):merge({},rows+rows,{}, {}, {})
    with pytest.raises(ValueError,match="Duplicate"):merge({},[{"name":"B","parameters":rows[0]["parameters"]*2}],{}, {}, {})

def test_typed_values():
    data=[{"name":"A","parameters":[{"name":"part","value":"001"},{"name":"count","value":"12"}]}]
    assert merge({},data,{"part":{"type":"string"},"count":{"type":"int32"}},{},{})["A"]["profile"]=={"part":"001","count":12}
    with pytest.raises(ValueError):merge({},data,{"part":{"type":"int32"}},{},{})
