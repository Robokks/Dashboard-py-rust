from desktop.settings import Settings
from desktop.auth import Accounts
from desktop.workflow import active_popup,popup_write,choose_recipe
from desktop.logging_engine import LoggingEngine
from desktop.viewers import manifests,tdms_view,excel
import pytest

def test_settings_and_popup(tmp_path):
    s=Settings(tmp_path)
    t={"connected":True,"sequence_on":True,"bench_status":1,"popup_id":105}
    assert active_popup(s.value,t)["id"]==105
    assert popup_write(s.value,t,105,"Reject")["address"]=="SIM.REJECT"
    assert active_popup(s.value,{**t,"bench_status":2}) is None
    assert choose_recipe(s.value,"001","P")=="DEMO"
    bad=s.value.copy();bad["critical"]={**bad["critical"],"interval_ms":0}
    with pytest.raises(ValueError):s.save(bad)
def test_account(tmp_path,monkeypatch):
    monkeypatch.setenv("DASHBOARD_BOOTSTRAP_PASSWORD","test-password-123")
    a=Accounts(tmp_path)
    assert a.login("admin","wrong") is None
    token=a.login("admin","test-password-123")
    assert a.identify(token)["role"]=="Admin"
    assert "test-password-123" not in a.path.read_text()
def test_tdms_cycle(tmp_path):
    s=Settings(tmp_path)
    e=LoggingEngine(tmp_path,s)
    t={"sequence_on":True,"connected":True,"speed":123}
    e.sample((1,100,t,None))
    e.sample((2,101,t,{"serial":"001","repeat_no":0}))
    e.sample((3,102,{**t,"sequence_on":False},None))
    e.sample((10,109,{**t,"sequence_on":False},None))
    e.close()
    m=manifests(tmp_path)
    assert {x["kind"] for x in m}=={"regular","critical"}
    d=tdms_view(tmp_path,m[0]["id"],["speed"],0,100)
    assert d["rows"] and d["rows"][0]==[123.]
    assert excel(d["channels"],d["rows"]).startswith(b"PK")
