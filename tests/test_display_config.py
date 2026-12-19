from copy import deepcopy
import pytest
from desktop.display_config import DisplayConfig,defaults,validate

PROFILE={"tags":[{"id":"speed"},{"id":"torque"}],"digital":["speed"],"trend":[{"tag":"speed","max":2000,"color":"#112233"}]}

def test_display_persistence(tmp_path):
    config=DisplayConfig(tmp_path,PROFILE)
    digital=config.values["digital"]
    assert len(digital["pages"][0]["slots"])==25
    digital["pages"][0]["slots"][0].update(alias="Input speed",minimum=0,maximum=2500,decimals=1)
    config.save("digital",digital)
    trend=config.values["trend"]
    trend["x_axis"]="elapsed"
    trend["plots"][0].update(minimum=-500,enabled=False)
    config.save("trend",trend)
    loaded=DisplayConfig(tmp_path,PROFILE)
    assert loaded.values["digital"]==digital
    assert loaded.values["trend"]==trend

def test_legacy_display_files_are_upgraded(tmp_path):
    (tmp_path/"digital-display.json").write_text('{"pages":[{"name":"Page 1","slots":['+','.join(['{"tag":"","alias":"","minimum":null,"maximum":null,"decimals":2}']*25)+']}] }')
    (tmp_path/"trend-display.json").write_text('{"plots":[]}')
    values=DisplayConfig(tmp_path,PROFILE).values
    assert values["digital"]["pages"][0]["slots"][0]["background"].startswith("#")
    assert values["trend"]["x_axis"]=="time"

@pytest.mark.parametrize("field,value",[("tag","unknown"),("minimum",float("nan")),("decimals",7),("maximum",-1)])
def test_invalid_digital(field,value):
    data=defaults(PROFILE)["digital"]
    slot=data["pages"][0]["slots"][0]
    slot["minimum"]=0
    slot[field]=value
    with pytest.raises(ValueError):validate("digital",data,PROFILE)

def test_invalid_trend():
    trend=defaults(PROFILE)["trend"]
    trend["plots"][0]["minimum"]=2000
    with pytest.raises(ValueError):validate("trend",trend,PROFILE)
    trend=defaults(PROFILE)["trend"]
    trend["plots"][0]["color"]="url(bad)"
    with pytest.raises(ValueError):validate("trend",trend,PROFILE)


def test_active_telegram_catalog_and_saved_configuration(tmp_path):
    from desktop.configuration.display_config import parameter_catalog
    profile={"tags":[{"id":"speed","label":"Speed","unit":"rpm"},
                     {"id":"lh_servo_position","label":"LH position","unit":"mm"}],
             "digital":["speed","lh_servo_position"],
             "trend":[{"tag":"speed","max":100,"color":"#112233"}]}
    old=DisplayConfig(tmp_path,profile)
    old.save("digital",old.values["digital"])
    old.save("trend",old.values["trend"])
    def row(name,source,index,sheet="Telegram",count=1):
        return dict(sheet=sheet,name=name,source=source,index=index,count=count,type="real32")
    mapping={"rows":[row("LH actual distance","lh_servo_position",0),
                     row("RH press actual load","",2),
                     row("array","",4,count=3),
                     row("fault","",0,sheet="Fault"),
                     row("recipe","",0,sheet="Recipe")]}
    catalog=parameter_catalog(profile,mapping,real=True)
    assert [t["id"] for t in catalog]==["lh_servo_position","RH press actual load"]
    assert catalog[0]["label"]=="LH actual distance" and catalog[0]["unit"]=="mm"
    assert catalog[1]["index"]==2
    config=DisplayConfig(tmp_path,profile,catalog)
    slots=config.values["digital"]["pages"][0]["slots"]
    assert slots[0]["tag"]=="" and slots[1]["tag"]=="lh_servo_position"
    assert config.values["trend"]["plots"]==[]
    # Loading a new map never rewrites a user's saved configurations.
    assert '"speed"' in (tmp_path/"digital-display.json").read_text()
    slots[2]["tag"]="RH press actual load"
    config.save("digital",config.values["digital"])
    # save() replaces the stored configuration with a validated deep copy.
    invalid=deepcopy(config.values["digital"])
    invalid["pages"][0]["slots"][2]["tag"]="speed"
    with pytest.raises(ValueError, match="Unknown display parameter"):
        config.save("digital",invalid)
    assert config.values["digital"]["pages"][0]["slots"][2]["tag"]=="RH press actual load"
    assert DisplayConfig(tmp_path,profile,catalog).values["digital"]==config.values["digital"]

def test_no_real_map_does_not_expose_demo_tags(tmp_path):
    from desktop.configuration.display_config import parameter_catalog
    profile={"tags":[{"id":"speed","label":"Speed","unit":"rpm"}],"digital":["speed"],"trend":[]}
    catalog=parameter_catalog(profile,{"rows":[]},real=True)
    assert catalog==[]
    config=DisplayConfig(tmp_path,profile,catalog)
    assert all(not s["tag"] for s in config.values["digital"]["pages"][0]["slots"])


def test_trend_manual_axis_and_alarm_limits_persist_independently(tmp_path):
    import json

    baseline=defaults(PROFILE)["trend"]
    baseline.pop("y_axes")
    plot=baseline["plots"][0]
    plot.pop("limit_minimum")
    plot.pop("limit_maximum")
    plot.update(minimum=0,maximum=2000)
    (tmp_path/"trend-display.json").write_text(json.dumps(baseline),encoding="utf8")
    config=DisplayConfig(tmp_path,PROFILE)
    trend=config.values["trend"]
    assert trend["y_axes"]=={}
    assert trend["plots"][0]["limit_minimum"] is None
    assert trend["plots"][0]["limit_maximum"] is None
    trend["y_axes"]={"rpm":{"minimum":-500,"maximum":500}}
    trend["plots"][0].update(limit_minimum=-1500,limit_maximum=1500)
    config.save("trend",trend)
    assert DisplayConfig(tmp_path,PROFILE).values["trend"]==trend
    trend["y_axes"]["rpm"]["minimum"]=600
    with pytest.raises(ValueError,match="Manual Y-axis minimum"):
        config.save("trend",trend)
    trend["y_axes"]={}
    trend["plots"][0].update(limit_minimum=1500,limit_maximum=1400)
    with pytest.raises(ValueError,match="Invalid trend signal limits"):
        config.save("trend",trend)
