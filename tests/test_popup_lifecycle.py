"""PLC-owned instruction occurrences, cancellation and simulator response receipts."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from desktop.app import app
from desktop.workflow import PopupManager


def test_held_trigger_priority_and_cancellation():
    config = {"popups": [
        {"id": 1, "trigger": "popup_id", "value": 10, "buttons": []},
        {"id": 2, "trigger": "step", "value": 5, "buttons": [{"label": "Inspect"}]},
        {"id": 3, "trigger": "popup_id", "value": 20, "buttons": [], "enabled": False},
    ]}
    telegram = {"connected": True, "sequence_on": True, "step": 5, "popup_id": 10}
    manager = PopupManager()
    manager.observe(config, telegram)
    step = manager.state()
    assert step["id"] == 2  # Simultaneous triggers: inspection before general information.
    for ident in (20, 10):
        manager.observe(config, {**telegram, "popup_id": ident})
        assert manager.state() == step
    manager.observe(config, {**telegram, "step": 6})
    info = manager.state()
    assert info["id"] == 1
    manager.observe(config, telegram)
    assert manager.state() == info  # An unrelated step change cannot dismiss a held ID.
    manager.observe(config, {**telegram, "step": 6, "popup_id": 20})
    assert manager.state() is None

    for cancelled in ({"faults": [-1, 201]}, {"bench_status": 2}, {"sequence_on": False}, {"connected": False}):
        manager.observe(config, telegram)
        old = manager.state()
        manager.observe(config, {**telegram, **cancelled})
        assert manager.state() is None
        manager.observe(config, telegram)
        assert manager.state()["occurrence"] != old["occurrence"]
        with pytest.raises(ValueError, match="occurrence"):
            manager.button(old["id"], old["occurrence"], "Inspect")


def login(client):
    result = client.post("/api/login", json={"name": "admin", "password": "popup-test-password"})
    assert result.status_code == 200
    return {"Cookie": "dashboard_session=" + result.cookies["dashboard_session"]}


@pytest.fixture
def simulator(tmp_path, monkeypatch):
    binary = Path("core/target/release") / ("dashboard-core.exe" if os.name == "nt" else "dashboard-core")
    monkeypatch.setenv("DASHBOARD_DATA", str(tmp_path))
    monkeypatch.setenv("DASHBOARD_CORE", str(binary.resolve()))
    monkeypatch.setenv("DASHBOARD_AUTO_COMMANDS", "0")
    monkeypatch.setenv("DASHBOARD_BOOTSTRAP_PASSWORD", "popup-test-password")
    with TestClient(app) as client:
        yield client


def import_buttons(client, buttons):
    rows = ["Record type,Popup ID,Trigger type,Trigger value,Title,Button,PLC write,Address,Type,Value",
            "Popup,105,Popup ID,105,Inspection,,,,,"]
    rows.extend("Button,105,,,," + ",".join(fields) for fields in buttons)
    result = client.post("/api/popup-config/import", params={"filename": "Popup_Master.csv"},
                         content="\n".join(rows).encode("utf8"))
    assert result.status_code == 200, result.text


def test_two_clients_retry_preemption_and_stale_responses(simulator):
    client = simulator
    first = login(client)
    # Independent browser sessions must not carry the previous login cookie.
    client.cookies.clear()
    second = login(client)

    def post(action, headers=first, **fields):
        return client.post("/api/sim", headers=headers, json={"action": action, **fields})

    def send(action, **fields):
        result = post(action, **fields)
        assert result.status_code == 200, result.text
        return result.json()

    import_buttons(client, [("OK", "Yes", "SIM.OK", "BOOL", "True"),
                            ("Reject", "Yes", "SIM.REJECT", "BOOL", "True"),
                            ("Seen", "No", "", "", "")])
    send("start")
    popup = send("popup", id=105)["popup"]
    key = {"id": popup["id"], "occurrence": popup["occurrence"]}
    assert post("popup_response", id=105, button="OK").status_code == 409
    assert post("popup_response", **key, button="Unknown").status_code == 409

    with ThreadPoolExecutor(2) as pool:
        competing = [pool.submit(post, "popup_response", session, **key, button=label)
                     for session, label in ((first, "OK"), (second, "Reject"))]
        results = [future.result() for future in competing]
    assert sorted(r.status_code for r in results) == [200, 409]
    accepted = next(r.json() for r in results if r.status_code == 200)
    receipt = accepted["popup"]["response"]
    assert receipt["write_enabled"] and accepted["sim_writes"] == {receipt["address"]: True}
    assert post("popup_response", second, **key, button=receipt["button"]).status_code == 200
    assert client.get("/api/state", headers=first).json()["popup"]["response"] == receipt
    events = [e for e in app.state.runtime.audit.tail() if e["action"] == "popup_response"]
    assert len(events) == 1 and events[0]["detail"]["occurrence"] == key["occurrence"]

    scan = send("request", command=1)
    assert scan["popup"] is None and scan["barcode_occurrence"]
    assert post("popup_response", **key, button=receipt["button"]).status_code == 409
    resumed = send("barcode", occurrence=scan["barcode_occurrence"], serial="A", part="P")
    assert resumed["popup"] == accepted["popup"]

    send("popup", id=0)
    reopened = send("popup", id=105)["popup"]
    assert reopened["occurrence"] != key["occurrence"]
    assert post("popup_response", **key, button="Seen").status_code == 409
    seen = send("popup_response", id=105, occurrence=reopened["occurrence"], button="Seen",
                address="M1000", value=True)
    assert not seen["popup"]["response"]["write_enabled"]
    assert seen["sim_writes"] == resumed["sim_writes"]
    waiting = send("request", command=1)
    disconnected = send("connect", enabled=False)
    assert disconnected["popup"] is None and disconnected["barcode_occurrence"] is None
    reconnected = send("connect", enabled=True)
    assert reconnected["barcode_occurrence"] != waiting["barcode_occurrence"]
    assert post("barcode", occurrence=waiting["barcode_occurrence"], serial="STALE", part="P").status_code == 409
    fault = send("fault", index=0, id=205)
    assert fault["barcode_occurrence"] is None and fault["popup"] is None
    assert fault["sim_writes"] == seen["sim_writes"]
    assert post("barcode", occurrence=reconnected["barcode_occurrence"], serial="STALE", part="P").status_code == 409
    send("clear_fault", index=0)
    last = send("popup", id=105)["popup"]
    stopped = send("stop")
    assert stopped["popup"] is None and stopped["sim_writes"] == seen["sim_writes"]
    assert post("popup_response", id=105, occurrence=last["occurrence"], button="Seen").status_code == 409


def test_mapped_bit_and_word_readback_and_cancellation(simulator, monkeypatch):
    from desktop.sim_plc import write_verified

    client = simulator
    login(client)
    runtime = app.state.runtime
    draft = client.get("/api/tags/editor").json()["slmp"]
    for name, address, kind in (("inspected", "M1000", "boolean"), ("inspection_code", "D3000", "uint32")):
        draft["rows"].append({"sheet": "PCWrite", "name": name, "source": name,
                              "address": address, "type": kind, "count": 1})
    saved = client.put("/api/tags/editor", json={"mode": "slmp", "value": draft})
    assert saved.status_code == 200, saved.text
    applied = client.post("/api/tags/apply-simulator")
    assert applied.status_code == 200, applied.text
    import_buttons(client, [("Accept", "Yes", "M1000", "Boolean", "True"),
                            ("Reject", "Yes", "D3000", "uint32", "74565")])

    def send(action, expected=200, **fields):
        result = client.post("/api/sim", json={"action": action, **fields})
        assert result.status_code == expected, result.text
        return result.json()

    send("start")
    occurrence = send("popup", id=105)["popup"]["occurrence"]
    key = {"id": 105, "occurrence": occurrence, "button": "Accept"}

    async def bad_readback(transfers, write, read, *, receipts=None):
        async def swapped_bit(address, count):
            return tuple(not bit for bit in await read(address, count))
        await write_verified(transfers, write, swapped_bit, receipts=receipts)

    with monkeypatch.context() as patch:
        patch.setattr("desktop.sim_plc.write_verified", bad_readback)
        assert "mismatch" in send("popup_response", expected=409, **key)["detail"]
    waiting = client.get("/api/state").json()["popup"]
    assert waiting["occurrence"] == occurrence and waiting["response"] is None
    assert ("M", 1000) not in runtime.sim_plc.memory
    accepted = send("popup_response", **key)
    assert runtime.sim_plc.memory["M", 1000] is True
    assert accepted["transfer_receipts"] == [{"group": "inspected", "address": "M1000", "count": 1, "verified": True}]

    send("popup", id=0)
    key = {"id": 105, "occurrence": send("popup", id=105)["popup"]["occurrence"], "button": "Reject"}

    async def fault_during_verification(transfers, write, read, *, receipts=None):
        await write_verified(transfers, write, read, receipts=receipts)
        await runtime.exchange({"action": "fault", "index": 0, "id": 205})

    with monkeypatch.context() as patch:
        patch.setattr("desktop.sim_plc.write_verified", fault_during_verification)
        send("popup_response", expected=409, **key)
    assert ("D", 3000) not in runtime.sim_plc.memory and "D3000" not in runtime.sim_writes
    assert client.get("/api/state").json()["popup"] is None
    send("clear_fault", index=0)
    key["occurrence"] = send("popup", id=105)["popup"]["occurrence"]
    rejected = send("popup_response", **key)
    assert [runtime.sim_plc.memory["D", n] for n in (3000, 3001)] == [0x2345, 0x0001]
    assert rejected["transfer_receipts"] == [{"group": "inspection_code", "address": "D3000", "count": 2, "verified": True}]

    async def stop_during_scan(transfers, write, read, *, receipts=None):
        await write_verified(transfers, write, read, receipts=receipts)
        if runtime.telegram["sequence_on"]:
            await runtime.exchange({"action": "stop"})

    scan = send("request", command=1)
    # PC heartbeat is intentionally updated by the independent poll loop.
    def event_memory():
        return {k:v for k,v in runtime.sim_plc.memory.items() if k != ("D",2567)}
    previous_memory = event_memory()
    with monkeypatch.context() as patch:
        patch.setattr("desktop.sim_plc.write_verified", stop_during_scan)
        send("barcode", expected=409, occurrence=scan["barcode_occurrence"], serial="OBSOLETE", part="P")
    assert event_memory() == previous_memory
    assert runtime.telegram["pc_ack"] == 0 and runtime.barcode is None
