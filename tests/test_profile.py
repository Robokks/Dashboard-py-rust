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
