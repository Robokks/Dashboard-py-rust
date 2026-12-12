from types import SimpleNamespace
from desktop.diagnostics.resources import disk_health, network_rates
from desktop.diagnostics.watchdog import task_state, thread_state

def test_disk_warning_thresholds():
    gib=1024**3
    assert disk_health(20*gib,100*gib)["disk_state"]=="healthy"
    assert disk_health(10*gib,100*gib)["disk_state"]=="warning"
    assert disk_health(5*gib,100*gib)["disk_state"]=="critical"
    assert disk_health(0,0)["disk_state"]=="unknown"
    assert disk_health(500,1000)["disk_state"]=="critical"

def test_network_counter_rates():
    first={"network_sent":100,"network_received":1000}
    second={"network_sent":200,"network_received":1500}
    assert network_rates(first,second,2)=={"network_tx_bps":50.0,"network_rx_bps":250.0}
    assert network_rates(second,first,1)=={"network_tx_bps":None,"network_rx_bps":None}
    assert network_rates({},first,1)["network_tx_bps"] is None

def test_watchdog_states():
    assert task_state(None)=="starting"
    assert task_state(SimpleNamespace(cancelled=lambda:False,done=lambda:False))=="running"
    assert task_state(SimpleNamespace(cancelled=lambda:True))=="stopped"
    assert task_state(SimpleNamespace(cancelled=lambda:False,done=lambda:True,exception=lambda:RuntimeError()))=="failed"
    assert thread_state(SimpleNamespace(thread=SimpleNamespace(is_alive=lambda:True)))=="running"
    assert thread_state(SimpleNamespace(thread=SimpleNamespace(is_alive=lambda:False)))=="stopped"
