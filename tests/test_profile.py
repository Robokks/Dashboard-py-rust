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


def test_servo_overview_load_label_and_existing_plc_binding():
    from desktop.configuration.profile import apply_seal_press_torque_overview
    keys={"T0_LH SERVO TORQUE":"LH Servo Load","T0_RH SERVO TORQUE":"RH Servo Load"}
    p=load_profile(ROOT,"seal-press-demo")
    assert all(key in p["overview"] for key in keys)
    for key,label in keys.items():
        tag=next(t for t in p["tags"] if t["id"]==key)
        assert (tag["label"],tag["unit"])==(label,"N")
    # Both restored torque profiles and older load-tag profiles remain supported.
    for overview in (list(keys),["lh_servo_press_load","rh_servo_press_load"]):
        restored={"id":"seal-press-demo","overview":overview,"tags":[
            {"id":key,"label":"Old Torque","unit":""} for key in keys]}
        apply_seal_press_torque_overview(restored)
        assert set(restored["overview"])==set(keys)
        assert {t["id"]:(t["label"],t["unit"]) for t in restored["tags"]}=={
            key:(label,"N") for key,label in keys.items()}
