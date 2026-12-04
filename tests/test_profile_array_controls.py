import asyncio
import pytest
from desktop.configuration.recipe_profiles import catalog,merge,export_csv,import_csv
from desktop.configuration.settings import DEFAULTS,validate
from desktop.plc.sim_plc import SimPLC,demo_map

def test_individual_values_pack_by_index_not_row_order():
    plc=SimPLC(demo_map({}))
    bindings={"profile":{"type":"int32","count":2}}
    rows=[{"name":"Holding time","value":"30","source":"profile","index":1},
          {"name":"Press force","value":"20","source":"profile","index":0}]
    data=catalog(DEFAULTS["recipes"],bindings)
    assert [r["value"] for r in data["profiles"][0]["parameters"]]==["1000","200"]
    data["profiles"].append({"name":"NEW","parameters":rows})
    recipes=merge(DEFAULTS["recipes"],data["profiles"],bindings,{}, {})
    assert recipes["NEW"]["profile"]=={"profile":[20,30]}
    assert validate({**DEFAULTS,"recipes":recipes})["recipes"]==recipes
    controls=catalog(recipes,bindings)["profiles"][1]["parameters"]
    assert [x["name"] for x in controls]==["Press force","Holding time"]
    assert import_csv(export_csv([{"name":"NEW","parameters":controls}]))==[{"name":"NEW","parameters":controls}]
    assert plc.prepare(recipes["NEW"],["profile"])[0][1][0].payload==(20,0,30,0)
    receipts=asyncio.run(plc.download(recipes["NEW"],["profile"]))
    assert all(r["verified"] for r in receipts)

@pytest.mark.parametrize("change",["missing","duplicate","array","range","unmapped"])
def test_reject_invalid_array_controls(change):
    bindings={"profile":{"type":"int16","count":2}}
    rows=[{"name":"A","value":"20","source":"profile","index":0},{"name":"B","value":"30","source":"profile","index":1}]
    if change=="missing":rows.pop()
    elif change=="duplicate":rows[1]["index"]=0
    elif change=="array":rows[0]["value"]="[20,30]"
    elif change=="range":rows[0]["value"]="65536"
    else:rows[0]["source"]="unknown"
    with pytest.raises(ValueError):merge({},[{"name":"NEW","parameters":rows}],bindings,{}, {})
