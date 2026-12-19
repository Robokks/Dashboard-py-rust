from pathlib import Path
import pytest
from desktop.profile import load_profile

ROOT=Path(__file__).resolve().parents[1]
def test_reuse_same_ui_with_two_profiles():
    a=load_profile(ROOT,"transmission-demo")
    b=load_profile(ROOT,"hydraulic-demo")
    assert a["overview"] != b["overview"]
    assert a["trend"] != b["trend"]
    assert a["mimic"] != b["mimic"]
    assert a["schema_version"]==b["schema_version"]==1

def test_bad_profile_name():
    with pytest.raises(ValueError):
        load_profile(ROOT,"../secret")


def test_default_seal_press_profile(monkeypatch):
    monkeypatch.delenv('DASHBOARD_PROFILE', raising=False)
    p=load_profile(ROOT)
    assert p['id']=='seal-press-demo'
    assert p['title']=='Bearing Press Test Rig'
    assert p['mimic_type']=='seal_press'
    assert not {'speed','torque','power'} & set(p['overview']+p['results']+p['digital'])

def test_seal_press_stroke_in_millimetres():
    p=load_profile(ROOT,"seal-press-demo")
    units={t["id"]:t["unit"] for t in p["tags"]}
    for side in ("lh","rh"):
        axis=p["press_motion"][side]
        assert (axis["retracted"],axis["extended"],axis["unit"])==(0,200,"mm")
        assert units[axis["tag"]]=="mm"
        assert units[side+"_servo_velocity"]=="mm/s"
