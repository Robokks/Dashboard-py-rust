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
