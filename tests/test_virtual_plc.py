import asyncio
import threading
import pytest
from pathlib import Path
from desktop.profile import load_profile
from desktop.sim_plc import SimPLC,demo_map
from desktop.virtual_slmp import VirtualTransport
from virtual_plc.server import Memory,Server

def test_live_tcp_and_ack_and_disconnect():
    mapping=demo_map(load_profile(Path(__file__).resolve().parents[1]))
    memory=Memory(mapping);server=Server(0,memory)
    worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
    async def run():
        plc=SimPLC(mapping);transport=VirtualTransport("127.0.0.1",server.server_address[1],.5);plc.wire=transport.client
        try:
            memory.edit("Telegram","lh_servo_position",42.5)
            memory.edit("DI","LH SERVO HOME",True)
            memory.machine(True);memory.request(1)
            snapshot=await transport.exchange({"action":"poll"},plc)
            assert snapshot["lh_servo_position"]==42.5
            assert snapshot["pc_command"]==1 and snapshot["sequence_on"]
            assert any(r["name"]=="LH SERVO HOME" and r["value"] for r in snapshot["io"]["DI"])
            await plc.events({"pc_ack":1})
            snapshot=await transport.exchange({"action":"poll"},plc)
            assert snapshot["pc_command"]==0 and snapshot["pc_ack"]==1
            await plc.heartbeat(1000)
            assert memory.read("D",2567,1)==(1000,)
            await plc.download({"profile":[1000,200]},["profile"])
            assert memory.read("D",2000,4)==(1000,0,200,0)
            memory.online=False
            with pytest.raises((OSError,EOFError,asyncio.IncompleteReadError)):await transport.exchange({"action":"poll"},plc)
            memory.online=True
            assert (await transport.exchange({"action":"poll"},plc))["connected"]
        finally:await transport.close()
    try:asyncio.run(run())
    finally:server.shutdown();server.server_close();worker.join()

def test_dashboard_lifecycle_over_real_slmp(tmp_path,monkeypatch):
    import time
    from copy import deepcopy
    from fastapi.testclient import TestClient
    from desktop.app import app
    from desktop.plc_engineering import DEFAULT,save_connection
    profile=load_profile(Path(__file__).resolve().parents[1],"seal-press-demo")
    mapping=demo_map(profile);memory=Memory(mapping);server=Server(0,memory)
    worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
    data=tmp_path/profile["id"];data.mkdir()
    config=deepcopy(DEFAULT);config.update(engine="virtual_slmp");config["slmp"]={"ip":"127.0.0.1","port":server.server_address[1]}
    save_connection(data/"plc-connection.json",config)
    monkeypatch.setenv("DASHBOARD_DATA",str(tmp_path))
    monkeypatch.setenv("DASHBOARD_PROFILE","seal-press-demo")
    monkeypatch.setenv("DASHBOARD_BOOTSTRAP_PASSWORD","virtual-test-password")
    monkeypatch.setenv("DASHBOARD_AUTO_COMMANDS","0")
    monkeypatch.setenv("DASHBOARD_DB_BACKEND","sqlite")
    def wait(c,predicate):
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            s=c.get("/api/state").json()
            if predicate(s):return s
            time.sleep(.05)
        raise AssertionError(str(s.get("error"))+" / "+str(s.get("telegram",{}).get("pc_command")))
    try:
        with TestClient(app) as c:
            assert c.post("/api/login",json={"name":"admin","password":"virtual-test-password"}).status_code==200
            assert c.put("/api/operators",json={"operators":[{"id":"OP-001","name":"Demo operator 1"}]}).status_code==200
            real_config=deepcopy(config);real_config["engine"]="real_slmp";real_config["slmp"]={"ip":"192.168.5.1","port":5000}
            assert c.put("/api/plc/connection/draft",json=real_config).status_code==200
            connection=c.get("/api/plc/connection").json()
            assert connection["draft"]==real_config
            assert connection["configuration"]==config
            assert connection["active_mode"]=="virtual_slmp"
            assert connection["map_saved"] is False
            assert connection["connection_api_revision"]==3
            assert c.get("/api/tags/editor").json()["slmp_saved"] is False
            assert c.put("/api/diagnostics/tcp",json={"action":"start"}).status_code==200
            wait(c,lambda s:s["read_healthy"])
            trace=c.get("/api/diagnostics/tcp").json()
            assert trace["connected"] and trace["capturing"]
            assert c.put("/api/diagnostics/tcp",json={"action":"send","hex":"00"}).status_code==400
            assert c.put("/api/diagnostics/tcp",json={"action":"stop"}).status_code==200
            demo=c.get("/api/tags/demo").json()
            assert demo==mapping
            assert c.put("/api/tags/editor",json={"mode":"slmp","value":demo}).status_code==200
            editor=c.get("/api/tags/editor").json()
            assert editor["slmp_saved"] and editor["slmp"]==demo
            assert editor["hardware"]=={"blocks":{},"rows":[]}
            assert c.put("/api/plc/connection",json=real_config).status_code==200
            assert c.get("/api/plc/connection").json()["configuration"]==real_config
            assert c.get("/api/plc/connection").json()["active_mode"]=="virtual_slmp"
            assert c.put("/api/plc/connection",json=config).status_code==200
            assert c.get("/api/plc/connection").json()["draft"] is None
            wait(c,lambda s:s["read_healthy"])
            assert c.get("/tools/sim").status_code==403
            assert c.post("/api/sim",json={"action":"start"}).status_code==409
            def send(action,**kw):
                r=c.post("/api/sim",json={"action":action,**kw})
                assert r.status_code==200,r.text
                return r.json()
            verified=send("download",recipe="DEMO",groups=["profile","setup","calibration","trip_limits"])
            assert all(r["verified"] and r["status"]=="verified" and r["matched_count"]==r["count"] for r in verified["transfer_receipts"])
            assert memory.read("D",2000,4)==(1000,0,200,0)
            # The saved Profile catalog is the same source used for manual and barcode downloads.
            assert c.get("/tools/profile").status_code==200
            response=c.get("/api/profile-catalog")
            assert response.status_code==200,response.text
            catalog=response.json()
            draft=catalog["profiles"]+[{"name":"QA-PROFILE","parameters":[{"name":"Force","value":"1234","source":"profile","index":0},{"name":"Time","value":"321","source":"profile","index":1}]}]
            response=c.put("/api/profile-catalog",json={"revision":catalog["revision"],"profiles":draft})
            assert response.status_code==200,response.text
            assert "QA-PROFILE" in c.get("/api/settings").json()["recipes"]
            assert c.put("/api/profile-catalog",json={"revision":catalog["revision"],"profiles":draft}).status_code==409
            assert c.get("/api/profile-catalog/export?kind=csv").status_code==200
            send("download",recipe="QA-PROFILE",groups=["profile"])
            assert memory.read("D",2000,4)==(1234,0,321,0)
            assert c.put("/api/settings/recipes",json={"mapping":{"P":"QA-PROFILE"}}).status_code==200
            response=c.put("/api/profile-catalog",json={"revision":response.json()["revision"],"profiles":draft[:1]})
            assert response.status_code==400
            memory.edit("Telegram","lh_servo_position",31.5)
            memory.edit("DI","LH SERVO HOME",True)
            wait(c,lambda s:s["telegram"].get("lh_servo_position")==31.5)
            assert any(r["value"] for r in c.get("/api/io").json()["groups"]["DI"] if r["name"]=="LH SERVO HOME")
            memory.machine(True);memory.request(1)
            s=wait(c,lambda s:s["telegram"].get("pc_command")==1 and s["barcode_occurrence"])
            send("barcode",serial="VIRTUAL-001",part="P",model="M",occurrence=s["barcode_occurrence"])
            assert memory.control("pc_ack")==1
            assert memory.read("D",2000,4)==(1234,0,321,0)
            memory.request(2);wait(c,lambda s:s["telegram"].get("pc_command")==2)
            uid=send("timestamp")["test"]["id"]
            memory.request(6);wait(c,lambda s:s["telegram"].get("pc_command")==6)
            send("datalog")
            assert memory.control("pc_ack")==6
            assert len(c.get("/api/reports/"+uid).json()["report"])==1
            memory.fault(0,205);wait(c,lambda s:s["telegram"].get("bench_status")==2)
            response=c.post("/api/faults/acknowledge",json={"ids":[205]})
            assert response.status_code==200 and response.json()=={"acknowledged_faults":[205],"plc_write":False}
            assert memory.read("D",1500,1)==(205,)
            assert c.post("/api/faults/acknowledge",json={"ids":[999]}).status_code==409
            send("fault_ack");assert memory.read("D",1500,1)==(205,)
            memory.fault(0,-1);memory.machine(False)
            wait(c,lambda s:s["test"] is None and not s["telegram"].get("sequence_on"))
            assert c.get("/api/reports/"+uid).json()["general"]["ended"]
            memory.online=False;wait(c,lambda s:not s["read_healthy"])
            before=memory.writes
            assert c.post("/api/sim",json={"action":"download","recipe":"DEMO","groups":["profile"]}).status_code==409
            time.sleep(.15);assert memory.writes==before
            memory.online=True;wait(c,lambda s:s["read_healthy"])
            assert c.post("/api/users",json={"name":"operator1","password":"operator-password","role":"Operator","permissions":["view"]}).status_code==200
            login=c.post("/api/login",json={"name":"operator1","password":"operator-password"})
            assert login.status_code==200 and login.json()["operator_required"]
            assert c.get("/api/state").status_code==401
            assert c.post("/api/sim",json={"action":"fault_ack"}).status_code==401
            assert c.get("/",follow_redirects=False).headers["location"]=="/operator-selection"
            assert c.get("/api/operator-selection").json()["operators"]==[{"id":"OP-001","name":"Demo operator 1"}]
            assert c.post("/api/operator-selection",json={"id":"invalid"}).status_code==400
            assert c.post("/api/operator-selection",json={"id":"OP-001"}).status_code==200
            assert c.get("/api/me").json()["operator"]=={"id":"OP-001","name":"Demo operator 1"}
            assert c.post("/api/operator-selection",json={"id":"OP-001"}).status_code==409
            assert c.get("/api/diagnostics/tcp").status_code==403
            assert c.get("/tools/tags").status_code==403
            assert c.get("/tools/profile").status_code==403
            assert c.get("/api/profile-catalog").status_code==403
            assert c.get("/tools/sim").status_code==403
            assert c.post("/api/sim",json={"action":"fault","index":0,"id":205}).status_code==403
            assert c.post("/api/sim",json={"action":"download","recipe":"DEMO","groups":["profile"]}).status_code==403
            assert c.put("/api/plc/write-enable",json={"enabled":True}).status_code==403
            assert app.state.runtime.operator_actor=="operator1"
            memory.fault(0,205);wait(c,lambda s:205 in s["telegram"]["faults"])
            response=c.post("/api/faults/acknowledge",json={"ids":[205]})
            assert response.status_code==200,response.text
            response=c.post("/api/sim",json={"action":"fault_ack"})
            assert response.status_code==200,response.text
            # PLC owns actual fault state; request never clears feedback memory.
            assert memory.read("D",1500,1)==(205,)
            memory.online=False;wait(c,lambda s:not s["read_healthy"])
            before=memory.writes
            assert c.post("/api/sim",json={"action":"fault_ack"}).status_code==409
            assert memory.writes==before
    finally:server.shutdown();server.server_close();worker.join()


def test_serial_only_combined_registration(tmp_path,monkeypatch):
    import time
    from copy import deepcopy
    from fastapi.testclient import TestClient
    from desktop.app import app
    from desktop.plc_engineering import DEFAULT,save_connection
    profile=load_profile(Path(__file__).resolve().parents[1],"seal-press-demo")
    memory=Memory(demo_map(profile));server=Server(0,memory)
    worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
    data=tmp_path/profile["id"];data.mkdir()
    config=deepcopy(DEFAULT);config.update(engine="virtual_slmp");config["slmp"]={"ip":"127.0.0.1","port":server.server_address[1]}
    save_connection(data/"plc-connection.json",config)
    monkeypatch.setenv("DASHBOARD_DATA",str(tmp_path));monkeypatch.setenv("DASHBOARD_PROFILE","seal-press-demo")
    monkeypatch.setenv("DASHBOARD_BOOTSTRAP_PASSWORD","gui-test-password")
    monkeypatch.setenv("DASHBOARD_AUTO_COMMANDS","0");monkeypatch.setenv("DASHBOARD_DB_BACKEND","sqlite")
    def wait(c,predicate):
        for _ in range(160):
            s=c.get("/api/state").json()
            if predicate(s):return s
            time.sleep(.05)
        raise AssertionError(str(s))
    try:
        with TestClient(app) as c:
            assert c.post("/api/login",json={"name":"admin","password":"gui-test-password"}).status_code==200
            wait(c,lambda s:s["read_healthy"])
            barcode=c.get("/api/settings").json()["barcode"];barcode.pop("mapping")
            barcode.update(scanner_enabled=False,scan_order="serial",default_serial="RIG-TEST",profile_download=False,combined_timestamp=True)
            assert c.put("/api/settings/barcode",json={"barcode":barcode}).status_code==200
            assert c.post("/api/sim",json={"action":"download","recipe":"DEMO","groups":["profile"]}).status_code==409
            assert c.put("/api/operators",json={"operators":[{"id":"0007","name":"Production operator 7"},{"id":"0008","name":"Production operator 8"}]}).status_code==200
            assert c.post("/api/users",json={"name":"line-user","password":"123","role":"Operator","permissions":["view","reports"]}).status_code==200
            login=c.post("/api/login",json={"name":"line-user","password":"123"})
            assert login.status_code==200 and login.json()["operator_required"]
            assert c.post("/api/operator-selection",json={"id":"0007"}).status_code==200
            initial=memory.read("D",2000,4)
            memory.machine(True);memory.request(1)
            s=wait(c,lambda s:s.get("barcode_occurrence"))
            response=c.post("/api/sim",json={"action":"barcode","occurrence":s["barcode_occurrence"],"serial":"IGNORED","part":"IGNORED","model":"IGNORED"})
            assert response.status_code==200,response.text
            s=response.json();test=s["test"]
            assert test["serial"]=="RIG-TEST" and test["part"]=="" and test["model"]==""
            assert test["operator"]=="Production operator 7"
            audit=[e for e in app.state.runtime.audit.tail() if e["action"]=="production operator registered"]
            assert any(e["actor"]=="line-user" and e["detail"]["operator_id"]=="0007" and e["detail"]["record_id"]==test["id"] for e in audit)
            # Changing login during the same test must not reattribute its record.
            assert c.post("/api/logout").status_code==200
            assert c.post("/api/login",json={"name":"line-user","password":"123"}).status_code==200
            assert c.post("/api/operator-selection",json={"id":"0008"}).status_code==200
            assert memory.read("D",2000,4)==initial and memory.control("pc_ack")==1
            assert not any(x["group"] in ("profile","part","model") for x in s["transfer_receipts"])
            memory.request(2);wait(c,lambda s:s["telegram"]["pc_command"]==2)
            response=c.post("/api/sim",json={"action":"timestamp"})
            assert response.status_code==200,response.text
            assert response.json()["test"]["id"]==test["id"]
            assert response.json()["test"]["operator"]=="Production operator 7"
            assert c.get("/api/reports/"+test["id"]).json()["general"]["operator"]=="Production operator 7"
    finally:server.shutdown();server.server_close();worker.join(5)

@pytest.mark.parametrize("kind,words",[("uint16",(1000,)),("int16",(1000,)),("uint32",(1000,0)),("int32",(1000,0)),("real32",(0,0x447A))])
def test_heartbeat_types_over_loopback_slmp(kind,words):
    mapping=demo_map(load_profile(Path(__file__).resolve().parents[1]))
    field=next(r for r in mapping["rows"] if r["sheet"]=="PCWrite" and r["source"]=="pc_heartbeat")
    field.update(address="D900",type=kind)
    memory=Memory(mapping);server=Server(0,memory)
    worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
    async def run():
        plc=SimPLC(mapping);transport=VirtualTransport("127.0.0.1",server.server_address[1],.5)
        plc.wire=transport.client
        try:
            await plc.heartbeat(1000)
            assert memory.read("D",900,len(words))==words
            await plc.heartbeat(0)
            assert memory.read("D",900,len(words))==(0,)*len(words)
        finally:await transport.close()
    try:asyncio.run(run())
    finally:server.shutdown();server.server_close();worker.join()

def test_physical_xy_read_only_over_loopback_slmp():
    mapping=demo_map(load_profile(Path(__file__).resolve().parents[1]))
    mapping["rows"]=[r for r in mapping["rows"] if r["sheet"] not in ("DI","DO")]
    for group,dev in (("DI","X"),("DO","Y")):
        mapping["blocks"][group.lower()]={"array_address":dev+"F[18]"}
        mapping["rows"].append(dict(sheet=group,name=dev+"10",index=1,type="boolean",count=1,source=""))
    memory=Memory(mapping);server=Server(0,memory)
    worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
    async def run():
        plc=SimPLC(mapping);transport=VirtualTransport("127.0.0.1",server.server_address[1],.5)
        try:
            memory.edit("DI","X10",True);memory.edit("DO","Y10",True)
            result=await transport.exchange({"action":"poll"},plc)
            assert result["io"]["DI"][0]["value"] is True
            assert result["io"]["DO"][0]["value"] is True
            for dev in ("X","Y"):
                with pytest.raises(PermissionError):await transport.client.write_block(dev+"10",(False,))
                assert await transport.client.read_block(dev+"10",1)==(True,)
        finally:await transport.close()
    try:asyncio.run(run())
    finally:server.shutdown();server.server_close();worker.join()
