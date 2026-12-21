import asyncio
from copy import deepcopy
from types import SimpleNamespace
import pytest
from desktop.real_slmp import RealPLC,RealTransport
from desktop.plc_engineering import DEFAULT,validate_connection
from desktop.slmp import SLMP3E
from desktop.tag_editor import default_map

def test_real_mode_is_explicit_and_starts_read_only():
    cfg=deepcopy(DEFAULT);cfg["engine"]="real_slmp";cfg["slmp"]["ip"]="192.168.1.10"
    assert validate_connection(cfg)==cfg
    with pytest.raises(ValueError):SLMP3E("192.168.1.10",5000)
    t=RealTransport("192.168.1.10",5000,1)
    assert not t.client.allow_write
    with pytest.raises(PermissionError):asyncio.run(t.client.write_block("D5000",(0,)))
    cfg["slmp"]["ip"]="127.0.0.1"
    with pytest.raises(ValueError):validate_connection(cfg)

def test_real_read_uses_configured_blocks_not_demo_addresses():
    m=default_map({})
    m["blocks"]["telegram"]["array_address"]="D4000[4]"
    m["blocks"]["fault"]["array_address"]="D4500[2]"
    m["rows"]=[dict(sheet="Fault",name="faults",index=0,type="int16",count=2,source="faults"),dict(sheet="Telegram",name="Step number",index=0,type="uint16",count=1,source="step")]
    m["blocks"]["di"]={"array_address":"M800[4]"}
    m["rows"].append(dict(sheet="DI",name="Home",index=2,type="boolean",count=1,source=""))
    plc=RealPLC(m);t=RealTransport("192.168.1.10",5000,1);calls=[]
    async def read(addr,count):
        calls.append((addr,count))
        return {"D4000":[12,0,0,0],"D4500":[65535,205],"M800":[False,False,True,False]}[addr]
    t.client=SimpleNamespace(read_block=read)
    result=asyncio.run(t.exchange({"action":"poll"},plc))
    assert calls==[("D4000",4),("D4500",2),("M800",4)]
    assert result["step"]==12 and result["faults"]==[-1,205]
    assert result["io"]["DI"][0]["value"] is True
    assert plc.commissioning_errors()
    m["rows"].append(dict(sheet="PCWrite",name="Bad",address="D4000",type="uint16",count=1,source="pc_heartbeat"))
    with pytest.raises(ValueError,match="overlaps"):RealPLC(m)


def test_real_tcp_without_map_never_reads_or_writes():
    plc=RealPLC({"blocks":{},"rows":[]});t=RealTransport("192.168.5.1",5015,1);calls=[]
    async def connect():calls.append("connect")
    async def unexpected(*args):raise AssertionError("No address configured")
    t.client=SimpleNamespace(connect=connect,read_block=unexpected,allow_write=False)
    result=asyncio.run(t.exchange({"action":"poll"},plc))
    assert calls==["connect"] and result["tcp_connected"] and not result["data_available"]
    assert not result["faults_available"] and result["sequence_on"] is None
    assert plc.commissioning_errors()

def test_partial_real_map_reads_only_configured_telegram():
    m={"blocks":{"telegram":{"array_address":"D4000[2]","word_order":"low_first"}},"rows":[dict(sheet="Telegram",name="Step",index=0,type="uint16",count=1,source="step")]}
    plc=RealPLC(m);t=RealTransport("192.168.5.1",5015,1);calls=[]
    async def read(addr,count):calls.append((addr,count));return (12,0)
    t.client=SimpleNamespace(read_block=read,allow_write=False)
    result=asyncio.run(t.exchange({"action":"poll"},plc))
    assert calls==[("D4000",2)] and result["step"]==12 and result["data_available"]
    assert not result["faults_available"] and plc.commissioning_errors()


def test_real_ready_flag_false_does_not_stale_successful_reads():
    from desktop.app import Runtime
    m={"blocks":{"telegram":{"array_address":"D4000[2]","word_order":"low_first"},"di":{"array_address":"M800[2]"}},
       "rows":[dict(sheet="Telegram",name="ready",index=0,type="uint16",count=1,source="connected"),
               dict(sheet="Telegram",name="step",index=1,type="uint16",count=1,source="step"),
               dict(sheet="DI",name="Home",index=0,type="boolean",count=1,source="")]}
    async def scenario():
        r=Runtime();r.real=True;r.virtual=True;r.sim_plc=RealPLC(m)
        r.transport=RealTransport("192.168.5.1",5015,1)
        ready=0
        async def read(addr,count):return (ready,12) if addr=="D4000" else (True,False)
        r.transport.client=SimpleNamespace(read_block=read,connected=True,allow_write=True)
        r.observe_prompts=lambda telegram:None
        try:
            snapshot=await r.exchange({"action":"poll"})
            assert snapshot["connected"] is False and snapshot["plc_ready_flag"] is False
            assert snapshot["step"]==12 and snapshot["io"]["DI"][0]["value"] is True
            assert snapshot["io"]["DI"][0]["quality"]=="good"
            assert r.read_healthy() and not r.control_ready() and r.writes_enabled()
            with pytest.raises(ValueError,match="control operation inhibited"):r.require_healthy_read()
            ready=1
            await r.exchange({"action":"poll"})
            assert r.read_healthy() and r.control_ready() and r.writes_enabled()
            r.transport.client.connected=False
            assert not r.read_healthy()
        finally:r.dbpool.shutdown()
    asyncio.run(scenario())


def test_group_read_quality_isolation_and_recovery():
    from desktop.plc.slmp import SLMPError
    m={"blocks":{"telegram":{"array_address":"D4000[3]","word_order":"low_first"},
                 "fault":{"array_address":"D4500[2]","word_order":"low_first"},
                 "di":{"array_address":"M800[2]"},"do":{"array_address":"M900[2]"}},
       "rows":[dict(sheet="Telegram",name="ready",index=0,type="uint16",count=1,source="connected"),
               dict(sheet="Telegram",name="float",index=1,type="real32",count=1,source="pressure"),
               dict(sheet="Fault",name="faults",index=0,type="int16",count=2,source="faults"),
               dict(sheet="DI",name="Home",index=0,type="boolean",count=1,source=""),
               dict(sheet="DO",name="Valve",index=0,type="boolean",count=1,source="")]}
    async def scenario():
        plc=RealPLC(m);t=RealTransport("192.168.5.1",5015,1)
        fail=True
        async def read(addr,count):
            if fail and addr=="M800":raise SLMPError(0xC056)
            return {"D4000":(0,0,0x7FC0),"D4500":(65535,65535),"M800":(False,False),"M900":(True,False)}[addr]
        t.client=SimpleNamespace(read_block=read,connected=True,allow_write=True)
        s=await t.exchange({"action":"poll"},plc)
        q=plc.acquisition.snapshot(True,1)
        assert q["Telegram"]["quality"]=="good" and s["pressure"] is None and s["connected"] is False
        assert q["DI"]["quality"]=="invalid" and q["DO"]["quality"]=="good"
        assert q["AI"]["quality"]=="not_configured" and s["faults"]==[-1,-1]
        assert s["io"]["DI"][0]["value"] is None and s["io"]["DO"][0]["value"] is True
        assert not t.client.allow_write
        fail=False
        await t.exchange({"action":"poll"},plc)
        assert plc.acquisition.snapshot(True,1)["DI"]["quality"]=="good" and not t.client.allow_write
        assert plc.acquisition.snapshot(False,1)["Telegram"]["quality"]=="stale"
        plc.acquisition.status["Telegram"]["last_tick"]-=2
        assert plc.acquisition.snapshot(True,1)["Telegram"]["quality"]=="stale"
    asyncio.run(scenario())

def test_group_read_length_failure_does_not_hide_fault_feedback():
    m={"blocks":{"telegram":{"array_address":"D4000[2]","word_order":"low_first"},
                 "fault":{"array_address":"D4500[2]","word_order":"low_first"}},
       "rows":[dict(sheet="Telegram",name="Step",index=0,type="uint16",count=1,source="step"),
               dict(sheet="Fault",name="faults",index=0,type="int16",count=2,source="faults")]}
    async def scenario():
        plc=RealPLC(m);t=RealTransport("192.168.5.1",5015,1)
        async def read(addr,count):return (0,) if addr=="D4000" else (65535,205)
        t.client=SimpleNamespace(read_block=read,connected=True,allow_write=True)
        s=await t.exchange({"action":"poll"},plc)
        q=plc.acquisition.snapshot(True,1)
        assert q["Telegram"]["quality"]=="invalid" and q["Fault"]["quality"]=="good"
        assert s["faults"]==[-1,205] and s["step"] is None and not t.client.allow_write
    asyncio.run(scenario())


def test_group_quality_published_only_after_complete_cycle():
    from desktop.plc.group_quality import GroupAcquisition
    from desktop.plc.slmp import SLMPError
    async def scenario():
        acquisition=GroupAcquisition({"Telegram":{("D",10)},"DI":{("M",20)}})
        async def read(addr,count):
            if addr=="M20":
                assert acquisition.status["Telegram"]["quality"]=="stale"
                raise SLMPError(0xC056)
            return (0,)
        client=SimpleNamespace(read_block=read,allow_write=True)
        await acquisition.acquire(client)
        assert acquisition.status["Telegram"]["quality"]=="good"
        assert acquisition.cycle_failed and not client.allow_write
        assert all(s["quality"]=="stale" for s in acquisition.snapshot(False,1).values())
    asyncio.run(scenario())


def test_real32_control_feedback_is_exact_and_not_rounded():
    from desktop.plc.real_slmp import control_integer
    import struct
    assert control_integer(0.0)==0 and control_integer(122.0)==122
    assert control_integer(1.5) is None and control_integer(float("nan")) is None
    assert control_integer(float(2**24)) is None and control_integer(True) is None
    m={"blocks":{"telegram":{"array_address":"D4000[6]","word_order":"low_first"}},
       "rows":[dict(sheet="Telegram",name="run",index=0,type="real32",count=1,source="sequence_on"),
               dict(sheet="Telegram",name="step",index=2,type="real32",count=1,source="step"),
               dict(sheet="Telegram",name="ready",index=4,type="real32",count=1,source="connected")]}
    async def scenario():
        plc=RealPLC(m);t=RealTransport("192.168.5.1",5015,1)
        async def read(addr,count):return struct.unpack("<6H",struct.pack("<3f",0.0,122.0,1.0))
        t.client=SimpleNamespace(read_block=read,connected=True,allow_write=False)
        s=await t.exchange({"action":"poll"},plc)
        assert s["sequence_on"] is False and s["step"]==122 and s["connected"] is True
        assert s["control_values_valid"] and not any("Invalid scalar" in e for e in plc.commissioning_errors())
    asyncio.run(scenario())

def test_saved_write_approval_is_one_time_and_map_bound(tmp_path):
    from desktop.plc import write_approval
    p=tmp_path/"approval";conn={"engine":"real_slmp","port":5015};mapping={"rows":[]}
    assert not write_approval.consume(p,conn,mapping)
    write_approval.save(p,conn,mapping)
    assert not write_approval.consume(p,{**conn,"port":5016},mapping) and not p.exists()
    write_approval.save(p,conn,mapping)
    assert write_approval.consume(p,conn,mapping) and not p.exists()
    assert not write_approval.consume(p,conn,mapping)


@pytest.mark.parametrize("bench,mode,expected_bench,expected_mode",[
    (0,0,2,2),(1,1,1,0),(2,3,0,3),(3,0,3,2),(4,2,None,None)])
def test_sml_physical_status_and_mode_codes(bench,mode,expected_bench,expected_mode):
    import struct
    m={"blocks":{"telegram":{"array_address":"D4000[4]","word_order":"low_first"}},
       "rows":[dict(sheet="Telegram",name="bench",index=0,type="real32",count=1,source="bench_status"),
               dict(sheet="Telegram",name="mode",index=2,type="real32",count=1,source="machine_mode")]}
    async def scenario():
        plc=RealPLC(m);t=RealTransport("192.168.5.1",5015,1)
        async def read(addr,count):return struct.unpack("<4H",struct.pack("<2f",float(bench),float(mode)))
        t.client=SimpleNamespace(read_block=read,connected=True,allow_write=False)
        s=await t.exchange({"action":"poll"},plc)
        assert s["bench_status"]==expected_bench and s["machine_mode"]==expected_mode
        assert s["plc_bench_status_code"]==bench and s["plc_machine_mode_code"]==mode
        assert s["mapped_tags"]["bench"]==bench and s["mapped_tags"]["mode"]==mode
        assert s["control_values_valid"]==(expected_bench is not None and expected_mode is not None)
        assert plc.acquisition.snapshot(True,1)["Telegram"]["quality"]=="good"
    asyncio.run(scenario())

def test_estop_blocks_control_and_sequence():
    from desktop.app import Runtime
    from desktop.operator.workflow import sequence_available
    r=Runtime()
    try:
        r.real=True;r.read_healthy=lambda:True
        r.telegram={"connected":True,"control_values_valid":True,"bench_status":3,"sequence_on":True,"faults":[-1]}
        assert not r.control_ready() and not sequence_available(r.telegram)
    finally:r.dbpool.shutdown()


@pytest.mark.parametrize("raw,logical,active",[
    ((65535,0,65535,0),[-1,-1,-1,-1],[]),
    ((0,14,65535,122),[-1,14,-1,122],[14,122]),
    ((0,65534,65535,14),[-1,-2,-1,14],[-2,14]),
])
def test_sml_fault_db_zero_and_minus_one_are_healthy(tmp_path,raw,logical,active):
    from desktop.operator.fault_catalog import FaultCatalog
    from desktop.operator.workflow import sequence_available
    m={"blocks":{"fault":{"array_address":"D4500[4]","word_order":"low_first"}},
       "rows":[dict(sheet="Fault",name="faults",index=0,type="int16",count=4,source="faults")]}
    async def scenario():
        plc=RealPLC(m);t=RealTransport("192.168.5.1",5015,1)
        async def read(addr,count):return raw
        t.client=SimpleNamespace(read_block=read,connected=True,allow_write=False)
        s=await t.exchange({"action":"poll"},plc)
        assert s["faults"]==logical
        assert s["plc_fault_values"]==[v-65536 if v>=32768 else v for v in raw]
        assert list(s["fault_words"])==list(raw)
        assert s["faults_available"] and plc.acquisition.snapshot(True,1)["Fault"]["quality"]=="good"
        assert [x["id"] for x in FaultCatalog(tmp_path,{}).active(s["faults"])]==active
        assert bool(sequence_available({**s,"connected":True,"sequence_on":True,"bench_status":1}))== (not active)
    asyncio.run(scenario())

@pytest.mark.parametrize("kind,words",[("uint16",(1000,)),("int16",(1000,)),("uint32",(1000,0)),("int32",(1000,0)),("real32",(0,0x447A))])
def test_real_heartbeat_configured_type_and_write_without_readback(kind,words):
    m={"blocks":{},"rows":[dict(sheet="PCWrite",name="PC HeartBeat",address="D900",type=kind,count=1,source="pc_heartbeat")]}
    plc=RealPLC(m);calls=[]
    async def write(addr,payload):
        calls.append((addr,tuple(payload)))
    async def read(addr,count):
        raise AssertionError("Heartbeat must not read back")
    plc.wire=SimpleNamespace(write_block=write,read_block=read)
    plc.write_guard=lambda:None
    async def scenario():
        assert await plc.heartbeat(1000)
    asyncio.run(scenario())
    assert calls==[("D900",words)]
    from desktop.plc.sim_plc import next_heartbeat
    assert next_heartbeat(999)==1000 and next_heartbeat(1000)==0

@pytest.mark.parametrize("addr,kind,count",[("M850","boolean",1),("D900","real32",2),("D900","string",1)])
def test_real_heartbeat_rejects_invalid_mapping(addr,kind,count):
    with pytest.raises(ValueError):
        RealPLC({"blocks":{},"rows":[dict(sheet="PCWrite",name="PC HeartBeat",address=addr,type=kind,count=count,source="pc_heartbeat")]})

def test_real_heartbeat_real32_rejects_overlapping_second_word():
    rows=[dict(sheet="PCWrite",name="PC HeartBeat",address="D900",type="real32",count=1,source="pc_heartbeat"),
          dict(sheet="PCWrite",name="Other",address="D901",type="uint16",count=1,source="other")]
    with pytest.raises(ValueError,match="overlaps"):
        RealPLC({"blocks":{},"rows":rows})

def test_real_xy_group_acquisition_uses_hex_and_reports_quality():
    m={"blocks":{"di":{"array_address":"X10[2]"},"do":{"array_address":"YF[2]"}},"rows":[
        dict(sheet="DI",name="Input",index=0,type="boolean",count=1,source=""),
        dict(sheet="DO",name="Output",index=1,type="boolean",count=1,source="")]}
    async def scenario():
        plc=RealPLC(m);t=RealTransport("192.168.5.1",5015,1);calls=[]
        async def read(addr,count):
            calls.append((addr,count))
            return (True,False) if addr=="X10" else (False,True)
        t.client=SimpleNamespace(read_block=read,connected=True,allow_write=False)
        snapshot=await t.exchange({"action":"poll"},plc)
        assert calls==[("X10",2),("YF",2)]
        assert snapshot["io"]["DI"][0]["value"] is True
        assert snapshot["io"]["DO"][0]["address"]=="Y10" and snapshot["io"]["DO"][0]["value"] is True
        q=plc.acquisition.snapshot(True,1)
        assert q["DI"]["address"]=="X10[2]" and q["DO"]["quality"]=="good"
    asyncio.run(scenario())

def test_popup_id_required_only_for_enabled_popup_id_triggers():
    plc=RealPLC({"blocks":{},"rows":[]})
    def missing(popups):
        return next(e for e in plc.commissioning_errors(popups=popups) if e.startswith("Missing Telegram"))
    assert "popup_id" in missing(None)
    assert "popup_id" in missing([{"trigger":"popup_id","enabled":True}])
    for catalog in ([],[{"trigger":"step","enabled":True}],[{"trigger":"popup_id","enabled":False}]):
        result=missing(catalog)
        assert "popup_id" not in result
        assert "heartbeat" in result and "request_id" in result


def test_plc_reset_no_ack_requires_explicit_command_binding():
    row=dict(sheet="Telegram",name="T0_PLC TO PC COMMAND",index=0,type="uint16",count=1,source="pc_command_no_ack")
    m={"blocks":{"telegram":{"array_address":"D100[1]","word_order":"low_first"}},"rows":[row]}
    plc=RealPLC(m)
    assert plc.plc_resets_command and plc.aliases["pc_command"]==row["name"]
    errors=plc.commissioning_errors()
    assert all("request_id" not in e and "pc_ack" not in e for e in errors)
    with pytest.raises(ValueError,match="forbids"):plc.prepare_events({"pc_ack":6})
    m["rows"].append(dict(sheet="PCWrite",name="ACK",address="D860",type="uint16",count=1,source="pc_ack"))
    assert any("Remove PCWrite pc_ack" in e for e in RealPLC(m).commissioning_errors())

def test_plc_reset_command_latch_no_duplicate_or_replay():
    from desktop.operator.workflow import PLCResetCommand
    c=PLCResetCommand()
    c.observe(True,6)
    assert not c.pending(6)
    c.observe(True,0);c.observe(True,6)
    first=c.claim(6);c.finish(first,True)
    for _ in range(4):
        c.observe(True,6)
        assert not c.pending(6)
    c.observe(True,0);c.observe(True,6)
    second=c.claim(6)
    assert first!=second
    c.finish(second,False);c.observe(True,6)
    assert not c.pending(6)
    c.observe(False,None);c.observe(True,6)
    assert not c.pending(6)
    c.observe(True,0);c.observe(True,1)
    third=c.claim(1)
    c.observe(True,2)
    assert not c.pending(2)
    c.observe(True,0);c.observe(True,2)
    c.finish(third,True)
    assert c.pending(2)


def test_plc_reset_ack_mapping_does_not_require_plc_heartbeat_or_request_id():
    row=dict(sheet="Telegram",name="T0_PLC TO PC COMMAND",index=0,type="uint16",count=1,source="pc_command_no_id")
    m={"blocks":{"telegram":{"array_address":"D100[1]","word_order":"low_first"}},"rows":[row]}
    plc=RealPLC(m)
    assert plc.plc_resets_command and plc.command_ack_required
    errors=plc.commissioning_errors()
    telegram=next(e for e in errors if e.startswith("Missing Telegram"))
    assert not any(x in telegram for x in ("heartbeat","request_id","pc_ack"))
    assert any(e.startswith("Missing PCWrite") and "pc_ack" in e and "pc_heartbeat" in e for e in errors)
    m["rows"].append(dict(sheet="PCWrite",name="ACK",address="D860",type="uint16",count=1,source="pc_ack"))
    plc=RealPLC(m)
    for cmd in (1,2,6):
        operations=plc.prepare_events({"pc_ack":cmd})
        assert operations[0][1][0].address=="D860"
        assert operations[0][1][0].payload==(cmd,)
    assert not any(e.startswith("Missing PCWrite") and "pc_ack" in e for e in plc.commissioning_errors())

@pytest.mark.parametrize("failure",[None,"database","ack","changed"])
@pytest.mark.parametrize("bench,sequence,faults",[(1,True,[-1]),(2,True,[42]),(2,False,[42]),(0,False,[-1])])
def test_plc_reset_ack_datalog_commits_before_matching_ack_without_duplicate(failure,bench,sequence,faults):
    from desktop.app import Runtime
    from desktop.operator.workflow import PLCResetCommand
    async def scenario():
        r=Runtime.__new__(Runtime)
        r.lock=asyncio.Lock();r.real=True;r.virtual=True;r.error=None;r.session="qa"
        r.command_latch=PLCResetCommand();r.pending_ack=None;r.transfer_receipts=[]
        r.settings=SimpleNamespace(value={"barcode":{}})
        r.test={"id":"test-1"};r.audit=SimpleNamespace(add=lambda *args:None)
        r.telegram={"connected":True,"sequence_on":sequence,"bench_status":bench,"faults":faults,"pc_command":6}
        r.require_healthy_read=lambda:None;r.fault_feedback_good=lambda:True
        calls=[]
        async def db(fn,*args):
            calls.append(("database",args[0]))
            if failure=="database":raise RuntimeError("DB failed")
            if failure=="changed":
                r.telegram["pc_command"]=0
                r.command_latch.observe(True,0)
        async def events(values,*,before_commit):
            before_commit()
            calls.append(("ack",values))
            if failure=="ack":raise RuntimeError("ACK unconfirmed")
            return []
        r.db=db;r.store=SimpleNamespace(report=lambda *args:None)
        r.sim_plc=SimpleNamespace(plc_resets_command=True,command_ack_required=True,report=lambda s:{},events=events)
        r.command_latch.observe(True,0);r.command_latch.observe(True,6)
        if failure:
            with pytest.raises((RuntimeError,ValueError)):await r.action({"action":"datalog"},"QA")
        else:
            await r.action({"action":"datalog"},"QA")
        assert calls[0][0]=="database"
        assert [c for c in calls if c[0]=="ack"]==([] if failure in ("database","changed") else [("ack",{"pc_ack":6})])
        # A return to zero ended the changed request. Do not manufacture a new
        # legitimate rising edge when testing rejection of the expired request.
        if failure!="changed":
            r.telegram["pc_command"]=6;r.command_latch.observe(True,6)
        with pytest.raises(ValueError):await r.action({"action":"datalog"},"QA")
        assert len([c for c in calls if c[0]=="database"])==1
        if not failure:
            first=calls[0][1]
            r.telegram["pc_command"]=0;r.command_latch.observe(True,0)
            r.telegram["pc_command"]=6;r.command_latch.observe(True,6)
            await r.action({"action":"datalog"},"QA")
            assert calls[2][0]=="database" and calls[2][1]!=first and calls[3]==("ack",{"pc_ack":6})
    asyncio.run(scenario())


@pytest.mark.parametrize("bench,sequence,healthy,expected",[
    (2,False,True,True),(0,False,True,True),(3,False,True,False),
    (1,True,True,False),(2,False,False,False)])
def test_manual_write_approval_allows_stopped_fault_not_estop_or_bad_feedback(tmp_path,monkeypatch,bench,sequence,healthy,expected):
    from desktop import app as module
    from desktop.app import Runtime
    r=Runtime.__new__(Runtime)
    r.real=True;r.profile={};r.test=None;r.pending_ack=None;r.running_connection={}
    r.settings=SimpleNamespace(value={"barcode":{},"popups":[{"enabled":True,"trigger":"popup_id"}]})
    r.sim_plc=SimpleNamespace(mapping={"rows":[]},aliases={},commissioning_errors=lambda barcode,*,popups: [] if popups==[] else ["Missing Telegram bindings: popup_id"])
    r.layout=SimpleNamespace(folder=lambda name:tmp_path)
    (tmp_path/"real-active-map.json").touch()
    monkeypatch.setattr(module,"MappingDraft",lambda path,*args,**kw:SimpleNamespace(path=path,load=lambda:r.sim_plc.mapping))
    monkeypatch.setattr(module,"load_connection",lambda path:{})
    r.telegram={"bench_status":bench,"plc_bench_status_code":{0:2,1:1,2:0,3:3}[bench],"sequence_on":sequence,"pc_command":0,"faults_available":True,"faults":[1,11,56],"plc_fault_values":[1,11,56]}
    r.read_healthy=lambda:healthy
    r.control_ready=lambda:healthy and bench!=3
    r.group_quality=lambda:{"Fault":{"quality":"good"}}
    assert (not r.write_commissioning_issues()) is healthy
    assert (not r.write_commissioning_issues(automatic=True)) is healthy
    assert any("Popup ID unmapped" in w for w in r.write_commissioning_warnings())

@pytest.mark.parametrize("bench,sequence,faults,command",[
    (0,False,[],0),(2,False,[1,11,56],0),(3,False,[4],0),
    (1,True,[],6)])
def test_real_fault_reset_is_a_plc_request_not_a_host_safety_reset(bench,sequence,faults,command):
    from desktop.app import Runtime
    r=Runtime()
    r.real=True;r.virtual=True;r.test=None;r.pending_ack=None
    r.read_healthy=lambda:True;r.writes_enabled=lambda:True
    r.control_ready=lambda:False
    r.telegram={"connected":False,"bench_status":bench,"sequence_on":sequence,"pc_command":command,"faults":faults}
    r.sim_plc=RealPLC({"blocks":{},"rows":[{"sheet":"PCWrite","name":"Reset","source":"fault_reset","address":"M850","type":"boolean","count":1}]})
    r.sim_plc.write_guard=r.require_healthy_read
    calls=[];memory={};audited=[]
    async def write(addr,payload):
        calls.append((addr,tuple(payload)));memory[addr]=tuple(payload)
    async def read(addr,count):return memory[addr]
    async def exchange(action):
        assert action=={"action":"fault_ack"}
        # PLC has not accepted/cleared any fault. Host must never fake clearance.
        return r.telegram
    r.exchange=exchange
    r.audit=SimpleNamespace(add=lambda *args:audited.append(args))
    r.sim_plc.wire=SimpleNamespace(write_block=write,read_block=read)
    async def scenario():
        assert r.fault_reset_block_reason()==""
        await r.action({"action":"fault_ack"},"QA")
        assert calls==[("M850",(True,)),("M850",(False,))]
        assert r.telegram["faults"]==faults
        assert audited
        r.read_healthy=lambda:False
        assert r.fault_reset_block_reason()
        with pytest.raises(ValueError,match="communication unavailable"):await r.action({"action":"fault_ack"},"QA")
        assert len(calls)==2
        r.read_healthy=lambda:True
        r.writes_enabled=lambda:False
        with pytest.raises(ValueError,match="write access unavailable"):await r.action({"action":"fault_ack"},"QA")
        assert len(calls)==2
        r.writes_enabled=lambda:True
        r.sim_plc.mapping["rows"]=[]
        with pytest.raises(ValueError,match="mapping required"):await r.action({"action":"fault_ack"},"QA")
        assert len(calls)==2
    try:asyncio.run(scenario())
    finally:r.dbpool.shutdown()


def test_verified_write_preference_survives_reopen_and_disconnect(tmp_path):
    from desktop.app import Runtime
    from desktop.plc import write_approval
    from desktop.operator.workflow import PLCResetCommand
    p=tmp_path/"approval"
    r=Runtime.__new__(Runtime);r.real=True;r.running_connection={"engine":"real_slmp"}
    r.settings=SimpleNamespace(value={"barcode":{}})
    r.sim_plc=SimpleNamespace(mapping={"rows":[]})
    r.transport=SimpleNamespace(client=SimpleNamespace(allow_write=False))
    r.command_latch=PLCResetCommand();r.write_approval_path=p
    r.audit=SimpleNamespace(add=lambda *args:None)
    r.arm_commissioned_writes()
    conn={**r.running_connection,"barcode_workflow":{}}
    assert r.writes_enabled() and not p.exists()
    r.invalidate_read()
    assert not r.writes_enabled() and r.remember_write_approval and r.restore_write_on_start
    r.write_commissioning_issues=lambda *,automatic:["PLC read groups are not healthy"]
    r.restore_commissioned_writes()
    assert not r.writes_enabled() and r.restore_write_on_start
    r.write_commissioning_issues=lambda *,automatic:[]
    r.restore_commissioned_writes()
    assert r.writes_enabled() and not r.restore_write_on_start
    r.invalidate_write()
    assert not r.writes_enabled() and r.remember_write_approval
    r.restore_commissioned_writes()
    assert r.writes_enabled()
    r.revoke_write_approval()
    assert not r.writes_enabled() and not p.exists()
    r.restore_commissioned_writes()
    assert not r.writes_enabled()


def test_saved_real_map_defaults_enabled_without_old_approval(tmp_path):
    from desktop.plc import write_approval
    p=tmp_path/"approval";conn={"engine":"real_slmp","port":5025};mapping={"rows":[]}
    assert not write_approval.default_enabled(p,conn,mapping,saved_map=False)
    assert not p.exists()
    assert write_approval.default_enabled(p,conn,mapping,saved_map=True)
    assert write_approval.default_enabled(p,conn,mapping,saved_map=True)
    assert not write_approval.default_enabled(p,{**conn,"port":5026},mapping,saved_map=True)
    write_approval.disable(p)
    assert not write_approval.default_enabled(p,conn,mapping,saved_map=True)
    write_approval.save(p,conn,mapping)
    assert write_approval.default_enabled(p,conn,mapping,saved_map=True)


def test_heartbeat_uses_communication_not_machine_interlock():
    m={"blocks":{},"rows":[dict(sheet="PCWrite",name="PC HeartBeat",address="D900",type="real32",count=1,source="pc_heartbeat")]}
    plc=RealPLC(m);calls=[]
    healthy=True
    def communication():
        if not healthy:raise ValueError("PLC offline")
    def control():raise ValueError("Machine operation inhibited")
    async def write(addr,payload):calls.append((addr,tuple(payload)))
    async def read(addr,count):return calls[-1][1]
    plc.wire=SimpleNamespace(write_block=write,read_block=read)
    plc.write_guard=control;plc.heartbeat_guard=communication
    async def scenario():
        nonlocal healthy
        assert await plc.heartbeat(1000)
        assert calls==[("D900",(0,0x447A))]
        healthy=False
        with pytest.raises(ValueError,match="PLC offline"):await plc.heartbeat(0)
        assert len(calls)==1
        healthy=True
        assert await plc.heartbeat(0)
        assert calls[-1]==("D900",(0,0))
        with pytest.raises(ValueError,match="Machine operation inhibited"):
            await plc.events({"pc_heartbeat":1})
    asyncio.run(scenario())


def test_plc_online_is_independent_of_group_and_machine_status():
    from desktop.app import Runtime
    from time import monotonic
    r=Runtime()
    r.real=True;r.profile={"poll_ms":50}
    client=SimpleNamespace(connected=True,timeout=1.0,last_response_tick=None)
    r.transport=SimpleNamespace(client=client)
    try:
        assert not r.plc_online()
        client.last_response_tick=monotonic()
        r.read_healthy=lambda:False
        r.telegram={"bench_status":3,"faults":[4]}
        assert r.plc_online()
        assert not r.read_healthy()
        client.last_response_tick=monotonic()-.75
        assert r.plc_online()
        client.last_response_tick=monotonic()-2
        assert not r.plc_online()
        client.last_response_tick=monotonic()
        client.connected=False
        assert not r.plc_online()
        client.connected=True
        client.last_response_tick=None
        assert not r.plc_online()
        client.last_response_tick=monotonic()
        assert r.plc_online()
    finally:r.dbpool.shutdown()


@pytest.mark.parametrize("cmd,words",[(1,(0,0x3F80)),(2,(0,0x4000)),(6,(0,0x40C0))])
def test_real32_ack_writes_verified_float_to_configured_address(cmd,words):
    m={"blocks":{},"rows":[
        dict(sheet="PCWrite",name="HEART BEAT",address="D900",type="real32",count=1,source="pc_heartbeat"),
        dict(sheet="PCWrite",name="PC ACK",address="D902",type="real32",count=1,source="pc_ack")]}
    plc=RealPLC(m)
    calls=[]
    async def write(addr,payload):
        calls.append(("write",addr,tuple(payload)))
    async def read(addr,count):
        calls.append(("read",addr,count))
        return words
    plc.wire=SimpleNamespace(write_block=write,read_block=read)
    plc.write_guard=lambda:None
    receipt=asyncio.run(plc.events({"pc_ack":cmd}))
    assert calls==[("write","D902",words),("read","D902",2)]
    assert receipt==[{"group":"pc_ack","address":"D902","count":2,"verified":True}]

@pytest.mark.parametrize("addr,kind,count",[("M850","boolean",1),("D902","real32",2),("D902","string",1)])
def test_real_ack_rejects_invalid_mapping(addr,kind,count):
    with pytest.raises(ValueError):
        RealPLC({"blocks":{},"rows":[dict(sheet="PCWrite",name="PC ACK",address=addr,type=kind,count=count,source="pc_ack")]})

def test_real32_ack_rejects_overlap_of_second_word():
    rows=[dict(sheet="PCWrite",name="PC ACK",address="D902",type="real32",count=1,source="pc_ack"),
          dict(sheet="PCWrite",name="Other",address="D903",type="uint16",count=1,source="other")]
    with pytest.raises(ValueError,match="overlaps"):
        RealPLC({"blocks":{},"rows":rows})


def test_real_barcode_preflight_keeps_request_and_ack_follows_verified_serial():
    from desktop.app import Runtime
    from desktop.operator.workflow import PLCResetCommand,PopupManager
    async def scenario():
        r=Runtime.__new__(Runtime)
        r.lock=asyncio.Lock();r.real=True;r.virtual=True;r.error=None;r.session="qa"
        r.command_latch=PLCResetCommand();r.pending_ack=None;r.transfer_receipts=[]
        r.settings=SimpleNamespace(value={"barcode":{"scanner_enabled":True,"scan_order":"serial","profile_download":False,"combined_timestamp":False},"popups":[]})
        r.sequence_actor="QA";r.sequence_operator=None;r.test=None;r.barcode=None;r.recipe=None
        r.sim_writes={};r.audit=SimpleNamespace(add=lambda *args:None)
        r.telegram={"connected":True,"sequence_on":True,"bench_status":1,"faults":[-1],"pc_command":1}
        r.require_healthy_read=lambda:None;r.fault_feedback_good=lambda:True
        r.transport=SimpleNamespace(broken=False);r.popup_manager=PopupManager()
        r.scan_key=None;r.scanner=SimpleNamespace(generation=None)
        r.sim_plc=RealPLC({"blocks":{"telegram":{"array_address":"D100[1]","word_order":"low_first"}},"rows":[
            dict(sheet="Telegram",name="Command",index=0,type="uint16",count=1,source="pc_command_no_id"),
            dict(sheet="PCWrite",name="Serial",address="D7000",type="string",count=8,source="serial"),
            dict(sheet="PCWrite",name="PC ACK",address="D902",type="real32",count=1,source="pc_ack")]})
        memory={};calls=[]
        async def write(addr,payload):
            calls.append(("write",addr,tuple(payload)));memory[addr]=tuple(payload)
        async def read(addr,count):
            calls.append(("read",addr,count));return memory[addr]
        r.sim_plc.wire=SimpleNamespace(write_block=write,read_block=read)
        r.command_latch.observe(True,0);r.command_latch.observe(True,1)
        r.observe_prompts(r.telegram)
        occurrence=r.barcode_occurrence
        with pytest.raises(ValueError,match="byte capacity"):
            await r.action({"action":"barcode","occurrence":occurrence,"serial":"TOO-LONG-123"},"QA")
        assert r.command_latch.pending(1) and calls==[]
        r.observe_prompts(r.telegram)
        assert r.barcode_occurrence==occurrence and "byte capacity" in r.command_error
        await r.action({"action":"barcode","occurrence":occurrence,"serial":"ABC123"},"QA")
        assert calls==[("write","D7000",(0x4241,0x3143,0x3332,0)),("read","D7000",4),
                       ("write","D902",(0,0x3F80)),("read","D902",2)]
        assert r.command_latch.status=="completed" and r.command_error is None
        r.observe_prompts(r.telegram)
        assert r.barcode_occurrence is None
    asyncio.run(scenario())


def test_operational_write_history_verifies_serial_ack_and_fault_reset_but_not_heartbeat():
    m={"blocks":{},"rows":[
        dict(sheet="PCWrite",name="Heartbeat",address="D900",type="real32",count=1,source="pc_heartbeat"),
        dict(sheet="PCWrite",name="ACK",address="D902",type="real32",count=1,source="pc_ack"),
        dict(sheet="PCWrite",name="Serial",address="D7000",type="string",count=8,source="serial"),
        dict(sheet="PCWrite",name="Reset",address="M850",type="boolean",count=1,source="fault_reset")]}
    plc=RealPLC(m); calls=[]; memory={}; failures=[]
    async def write(addr,payload):
        calls.append(("write",addr));memory[addr]=tuple(payload)
    async def read(addr,count):
        calls.append(("read",addr))
        return memory[addr] if addr!="D902" else (0,0)
    plc.wire=SimpleNamespace(write_block=write,read_block=read)
    plc.wire_failure=lambda:failures.append(True)
    async def scenario():
        await plc.heartbeat(10)
        assert calls==[("write","D900")] and not getattr(plc,"write_history",[])
        await plc.events({"serial":"ABC123"})
        await plc.events({"fault_reset":True})
        with pytest.raises(RuntimeError,match="mismatch"):
            await plc.events({"pc_ack":1})
        assert calls==[("write","D900"),("write","D7000"),("read","D7000"),
                       ("write","M850"),("read","M850"),("write","D902"),("read","D902")]
        serial,reset,ack=plc.write_history
        assert serial["requested"]=="ABC123" and serial["expected"]==serial["actual"] and serial["verified"]
        assert reset["expected"]==reset["actual"]==[True] and reset["verified"]
        assert ack["requested"]==1 and ack["expected"]==[0,0x3F80] and ack["actual"]==[0,0] and not ack["verified"]
        assert ack["status"]=="mismatch" and failures==[True]
        for _ in range(55):await plc.events({"serial":"ABC123"})
        assert len(plc.write_history)==50
    asyncio.run(scenario())


def test_scanner_queue_auto_writes_serial_then_ack():
    from desktop.app import Runtime
    from desktop.operator.workflow import PLCResetCommand,PopupManager
    async def scenario():
        r=Runtime.__new__(Runtime)
        r.lock=asyncio.Lock();r.real=True;r.virtual=True;r.error=None;r.session="qa"
        r.command_latch=PLCResetCommand();r.pending_ack=None;r.transfer_receipts=[]
        r.settings=SimpleNamespace(value={"barcode":{"scanner_enabled":True,"scan_order":"serial","profile_download":False,"combined_timestamp":False},"popups":[]})
        r.sequence_actor="QA";r.sequence_operator=None;r.test=None;r.barcode=None;r.recipe=None
        r.sim_writes={};r.audit=SimpleNamespace(add=lambda *args:None)
        r.telegram={"connected":True,"sequence_on":True,"bench_status":1,"faults":[-1],"pc_command":1}
        r.require_healthy_read=lambda:None;r.fault_feedback_good=lambda:True
        r.transport=SimpleNamespace(broken=False);r.popup_manager=PopupManager()
        r.scan_key=None;r.scanner=SimpleNamespace(generation=None)
        r.auto_commands=True;r.writes_enabled=lambda:True;r.command_retries=0
        r.sim_plc=RealPLC({"blocks":{"telegram":{"array_address":"D100[1]","word_order":"low_first"}},"rows":[
            dict(sheet="Telegram",name="Command",index=0,type="uint16",count=1,source="pc_command_no_id"),
            dict(sheet="PCWrite",name="Serial",address="D7000",type="string",count=8,source="serial"),
            dict(sheet="PCWrite",name="PC ACK",address="D902",type="real32",count=1,source="pc_ack")]})
        memory={};calls=[]
        async def write(addr,payload):
            calls.append(("write",addr,tuple(payload)));memory[addr]=tuple(payload)
        async def read(addr,count):
            calls.append(("read",addr,count));return memory[addr]
        r.sim_plc.wire=SimpleNamespace(write_block=write,read_block=read)
        r.command_latch.observe(True,0);r.command_latch.observe(True,1)
        r.observe_prompts(r.telegram)
        occurrence=r.barcode_occurrence
        # Same queue shape emitted by the real COM reader, including request identity.
        from collections import deque
        queue=deque([("old-request","STALE"),(occurrence,"ABC123")])
        r.scanner.take=lambda:queue.popleft() if queue else None
        r.collect_barcode_scans()
        assert r.scan_fields=={"serial":"ABC123"}
        worker=asyncio.create_task(r.process_commands())
        try:
            for _ in range(100):
                if r.command_latch.status=="completed":break
                await asyncio.sleep(.02)
            assert r.command_latch.status=="completed",r.command_error
        finally:
            worker.cancel()
            with pytest.raises(asyncio.CancelledError):await worker
        assert calls==[("write","D7000",(0x4241,0x3143,0x3332,0)),("read","D7000",4),
                       ("write","D902",(0,0x3F80)),("read","D902",2)]
        assert r.command_latch.status=="completed" and r.command_error is None
        r.observe_prompts(r.telegram)
        assert r.barcode_occurrence is None
    asyncio.run(scenario())



def test_abort_datalog_latch_arms_while_fault_active():
    from desktop.app import Runtime
    from desktop.operator.workflow import PLCResetCommand
    r=Runtime.__new__(Runtime)
    r.real=True;r.sim_plc=SimpleNamespace(plc_resets_command=True)
    r.command_latch=PLCResetCommand()
    r.control_ready=lambda:True;r.writes_enabled=lambda:True;r.fault_feedback_good=lambda:True
    r.telegram={"connected":True,"sequence_on":False,"bench_status":2,"faults":[42],"pc_command":0}
    r.observe_command_latch()
    r.telegram["pc_command"]=6;r.observe_command_latch()
    assert r.command_latch.pending(6)
    r.telegram["pc_command"]=0;r.observe_command_latch()
    r.telegram["pc_command"]=1;r.observe_command_latch()
    assert not r.command_latch.pending(1)
    r.telegram["pc_command"]=0;r.observe_command_latch()
    r.fault_feedback_good=lambda:False
    r.telegram["pc_command"]=6;r.observe_command_latch()
    assert not r.command_latch.pending(6)


def test_stopped_sequence_retains_master_until_final_datalog(monkeypatch):
    import desktop.app as app_module
    from desktop.app import Runtime
    from desktop.operator.workflow import PLCResetCommand
    async def scenario():
        clock=[100]
        monkeypatch.setattr(app_module,"monotonic",lambda:clock[0])
        r=Runtime.__new__(Runtime)
        r.real=True;r.sim_plc=SimpleNamespace(plc_resets_command=True)
        r.command_latch=PLCResetCommand();r.lock=asyncio.Lock()
        r.test={"id":"ABORT"};r.barcode=("ABORT","","");r.sequence_actor="QA";r.sequence_operator=None;r.pending_ack=None
        r.logger=SimpleNamespace(submit=lambda *args:None)
        finished=[]
        async def db(fn,*args):finished.append(args[0])
        r.db=db;r.finish_test_record=lambda uid:None
        r.telegram={"connected":True,"sequence_on":False,"bench_status":2,"faults":[42],"pc_command":0}
        await r.finalize_stopped_sequence(r.telegram,True)
        assert r.test["id"]=="ABORT" and not finished
        clock[0]=104;r.telegram["pc_command"]=6
        r.command_latch.observe(True,0);r.command_latch.observe(True,6)
        assert r.datalog_available(r.telegram)
        clock[0]=110
        await r.finalize_stopped_sequence(r.telegram,False)
        assert r.test["id"]=="ABORT" and not finished
        token=r.command_latch.claim(6);r.command_latch.finish(token,True)
        await r.finalize_stopped_sequence(r.telegram,False)
        assert finished==["ABORT"] and r.test is None
        await r.finalize_stopped_sequence(r.telegram,False)
        assert finished==["ABORT"]
    asyncio.run(scenario())


def test_display_identity_clears_once_only_on_sequence_on_step_zero():
    from desktop.app import Runtime
    r=Runtime.__new__(Runtime);r.read_healthy=lambda:True
    r.test={"id":"active-report","serial":"AB123","repeat_no":4}
    r.set_component_identity(("AB123","","Model A"),{"model_no":11})
    r.update_identity_master(r.test)
    assert r.component_identity["serial"]=="AB123" and r.component_identity["repeat_no"]==4
    r.observe_identity_reset({"connected":True,"sequence_on":True,"step":130})
    r.observe_identity_reset({"connected":True,"sequence_on":False,"step":0})
    assert r.component_identity["model_no"]==11 and r.test["id"]=="active-report"
    r.observe_identity_reset({"connected":True,"sequence_on":True,"step":0})
    assert r.component_identity=={} and r.test["id"]=="active-report"
    r.update_identity_master(r.test)
    assert r.component_identity=={}
    r.set_component_identity(("CD987","","Model B"),{"model_no":22})
    r.observe_identity_reset({"connected":True,"sequence_on":True,"step":0})
    assert r.component_identity["serial"]=="CD987"
    r.observe_identity_reset({"connected":True,"sequence_on":True,"step":1})
    r.read_healthy=lambda:False
    r.observe_identity_reset({"connected":True,"sequence_on":True,"step":0})
    assert r.component_identity["serial"]=="CD987"
    r.read_healthy=lambda:True
    r.observe_identity_reset({"connected":True,"sequence_on":True,"step":0})
    assert not r.component_identity and r.test["id"]=="active-report"


@pytest.mark.parametrize("bench,sequence,permit,healthy,write_enabled,allowed",[
    (0,False,None,True,True,True),
    (2,False,None,True,True,True),
    (3,False,None,True,True,True),
    (1,True,None,True,True,False),
    (1,True,1.0,True,True,True),
    (2,True,1,True,True,True),
    (1,True,0,True,True,False),
    (1,True,"1",True,True,False),
    (0,False,0,True,True,False),
    (1,True,1,False,True,False),
    (1,True,1,True,False,False),
])
def test_manual_configuration_download_is_independent_of_fault_control(bench,sequence,permit,healthy,write_enabled,allowed):
    from desktop.app import Runtime
    r=Runtime.__new__(Runtime)
    r.real=True
    r.read_healthy=lambda:healthy
    r.writes_enabled=lambda:write_enabled
    r.invalidate_read=lambda:None
    r.control_ready=lambda:False
    r.sim_plc=SimpleNamespace(aliases={} if permit is None else {"configuration_download_ready":"Download ready"})
    r.telegram={"bench_status":bench,"sequence_on":sequence,"faults":[1,2],
                "configuration_download_ready":permit}
    assert (not r.configuration_download_block_reason()) is allowed
    if allowed:r.require_configuration_download()
    else:
        with pytest.raises(ValueError):r.require_configuration_download()
    with pytest.raises(ValueError):r.require_healthy_read()


def test_configuration_transfer_guard_preserves_default_machine_guard_and_readback():
    from desktop.plc.sim_plc import SimPLC
    plc=RealPLC({"blocks":{},"rows":[{"sheet":"Calibration","name":"Gain","source":"gain",
              "address":"D3000","type":"real32","count":1}]})
    calls=[];memory={};checks=[]
    def default_guard():raise ValueError("Machine guard")
    def transfer_guard():checks.append(True)
    plc.write_guard=default_guard
    async def write(addr,payload):
        calls.append(addr);memory[addr]=tuple(payload)
    async def read(addr,count):return memory[addr]
    plc.wire=SimpleNamespace(write_block=write,read_block=read)
    async def scenario():
        recipe={"calibration":{"gain":1.0}}
        receipts=await plc.download(recipe,["calibration"],guard=transfer_guard)
        assert receipts[0]["verified"] is True
        assert calls==["D3000"] and len(checks)>=2
        assert plc.write_guard is default_guard
        with pytest.raises(Exception,match="Machine guard"):
            await plc.download(recipe,["calibration"])
        assert calls==["D3000"]
    asyncio.run(scenario())
