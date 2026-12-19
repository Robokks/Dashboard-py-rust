import pytest
from desktop.probes import Probes
def test_error_probe():
    p=Probes()
    with pytest.raises(ValueError):
        with p.measure("PLC","PLC.WRITE","req1"):raise ValueError("simulated")
    assert p.snapshot()["metrics"]["PLC"]["errors"]==1
    assert p.snapshot()["events"][0]["tracking_id"]=="req1"
