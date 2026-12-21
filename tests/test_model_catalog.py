from types import SimpleNamespace
import asyncio
import pytest
from desktop.configuration.model_catalog import ModelCatalog,revision,selection,match_serial,plc_values,bindings,legacy_profile_required

def row(name="Model A",pattern="AB",mode="master"):
    return {"name":name,"model_no":11,"pattern":pattern,"match_mode":mode,
            "programs":[{"label":"Test 1","value":1},{"label":"Test 2","value":2},{"label":"Test 11","value":3}],"preferred":None}

def test_catalog_preference_and_pattern_matching(tmp_path):
    c=ModelCatalog(tmp_path)
    assert c.read()=={"models":[],"write_to_plc":False,"selected":None}
    a=c.edit(revision(c.read()),[row(),row("Model B","CD")],True)
    with pytest.raises(ValueError,match="Select a drive program"):match_serial(a,"AB123",{"serial_start":0,"serial_length":2})
    a=c.select(a,selection(a["models"],"Model A","Test 11"))
    assert match_serial(a,"ab123",{"serial_start":0,"serial_length":2})=={"model":"Model A","model_no":11,"program":"Test 11","program_value":3}
    assert ModelCatalog(tmp_path).read()==a
    with pytest.raises(ValueError,match="No model"):match_serial(a,"ZZ123")
    with pytest.raises(ValueError):c.edit("old",[],False)
    b=c.edit(revision(a),[row("Model B","CD")],False)
    assert b["selected"] is None and match_serial(b,"ZZ")==None
    with pytest.raises(ValueError):c.edit(revision(b),[row(),row("Duplicate","AB")],True)
    ambiguous={**a,"models":[a["models"][0],row("Overlap","AB")]}
    with pytest.raises(ValueError,match="multiple"):match_serial(ambiguous,"AB123",{"serial_start":0,"serial_length":2})

def test_drive_mapping_requires_real32():
    model=dict(sheet="PCWrite",name="Model",address="D910",type="real32",count=1,source="model_no")
    program=dict(sheet="PCWrite",name="Drive",address="D912",type="real32",count=1,source="drive_program_no")
    v=selection([row()],"Model A","Test 2")
    assert plc_values(v,{"rows":[model,program]})=={"model_no":11,"drive_program_no":2}
    with pytest.raises(ValueError):plc_values(v,{"rows":[{**model,"type":"string","count":10},program]})
    for bad in [{**program,"count":2},{**program,"type":"string"},{**program,"address":"M10"},
                {**program,"address":"D910"},{**program,"address":"D911"},
                {**program,"address":"D909"},{**program,"address":"Dfoo"}]:
        with pytest.raises(ValueError):plc_values(v,{"rows":[model,bad]})

def test_each_model_keeps_its_own_selected_program(tmp_path):
    c=ModelCatalog(tmp_path)
    a=c.edit(revision(c.read()),[row(),{**row("Model B","CD"),"model_no":22}],True)
    a=c.select(a,selection(a["models"],"Model A","Test 11"))
    a=c.select(a,selection(a["models"],"Model B","Test 2"))
    a=ModelCatalog(tmp_path).read()
    master={"serial_start":2,"serial_length":2}
    assert match_serial(a,"XXAB123",master)["program_value"]==3
    assert match_serial(a,"XXCD123",master)["program_value"]==2
    assert match_serial(a,"XXCD123",master)["model_no"]==22

def test_matching_barcode_writes_serial_model_program_then_real_ack(tmp_path):
    from desktop.app import Runtime
    from desktop.plc.real_slmp import RealPLC
    from desktop.operator.workflow import PLCResetCommand,PopupManager
    async def scenario(recipe_tags=False,profile_download=False,mismatch=False,no_program=False,reject_mismatch=False,adapters=False,adapter_mismatch=False):
        r=Runtime.__new__(Runtime)
        r.lock=asyncio.Lock();r.real=True;r.virtual=True;r.error=None;r.session="qa"
        r.command_latch=PLCResetCommand();r.pending_ack=None;r.transfer_receipts=[]
        r.settings=SimpleNamespace(value={"barcode":{"scanner_enabled":True,"scan_order":"serial","profile_download":profile_download,"combined_timestamp":False,"serial_start":0,"serial_length":2},"popups":[]})
        r.sequence_actor="QA";r.sequence_operator=None;r.test=None;r.barcode=None;r.recipe=None;r.sim_writes={};r.audit=SimpleNamespace(add=lambda *args:None)
        r.telegram={"connected":True,"sequence_on":True,"bench_status":1,"faults":[-1],"pc_command":1}
        r.require_healthy_read=lambda:None;r.fault_feedback_good=lambda:True
        r.transport=SimpleNamespace(broken=False);r.popup_manager=PopupManager();r.scan_key=None;r.scanner=SimpleNamespace(generation=None)
        r.models=ModelCatalog(tmp_path)
        v=r.models.edit(revision(r.models.read()),[row()],True)
        if adapters:
            v=r.models.import_adapters(revision(v),["Front","Rear","Special"])
        if not no_program:
            selected=selection(v["models"],"Model A","Test 11")
            if adapters:selected["adapter_selection"]=[True,False,True]
            r.models.select(v,selected)
        r.sim_plc=RealPLC({"blocks":{"telegram":{"array_address":"D100[1]","word_order":"low_first"}},"rows":[
            dict(sheet="Telegram",name="Command",index=0,type="uint16",count=1,source="pc_command_no_id"),
            dict(sheet="PCWrite",name="Serial",address="D7000",type="string",count=8,source="serial"),
            dict(sheet="Recipe" if recipe_tags else "PCWrite",name="Model",address="D4000" if recipe_tags else "D910",type="real32",count=1,source="model_no"),
            dict(sheet="Recipe" if recipe_tags else "PCWrite",name="Program",address="D4002" if recipe_tags else "D912",type="real32",count=1,source="prg_no" if recipe_tags else "drive_program_no"),
            dict(sheet="PCWrite",name="PC ACK",address="D902",type="real32",count=1,source="pc_ack")]+([dict(sheet="PCWrite",name="Adapters",address="M600",type="boolean",count=3,source="adapter_selection")] if adapters else [])})
        memory={};calls=[]
        async def write(addr,payload):
            calls.append(("write",addr,tuple(payload)));memory[addr]=tuple(payload)
        async def read(addr,count):
            calls.append(("read",addr,count));
            if adapter_mismatch and addr=="M600":return (False,False,False)
            return (0,0) if (mismatch and addr=="D4002") or (reject_mismatch and addr=="D4000") else memory[addr]
        r.sim_plc.wire=SimpleNamespace(write_block=write,read_block=read)
        r.command_latch.observe(True,0);r.command_latch.observe(True,1);r.observe_prompts(r.telegram)
        occurrence=r.barcode_occurrence
        model_addr,program_addr=("D4000","D4002") if recipe_tags else ("D910","D912")
        wrong="AB123" if no_program else "ZZ123"
        if reject_mismatch:
            with pytest.raises(RuntimeError,match="readback mismatch"):await r.action({"action":"barcode","occurrence":occurrence,"serial":wrong},"QA")
            assert r.command_latch.status=="failed" and not any(c[1]=="D902" for c in calls)
            return
        with pytest.raises(ValueError,match="Select a drive program" if no_program else "No model"):
            await r.action({"action":"barcode","occurrence":occurrence,"serial":wrong},"QA")
        assert calls==[("write","D7000",(0x4241 if no_program else 0x5a5a,0x3231,0x0033,0)),("read","D7000",4),
                       ("write",model_addr,(0,0xbf80)),("read",model_addr,2)]
        assert r.command_latch.pending(1) and r.barcode_rejection["serial"]==wrong
        assert r.scan_attempt==1 and r.scan_fields=={} and r.barcode is None
        with pytest.raises(ValueError,match="attempt changed"):
            await r.action({"action":"barcode","occurrence":occurrence,"serial":wrong,"scan_attempt":0},"QA")
        if no_program:r.models.select(v,selection(v["models"],"Model A","Test 11"))
        queue=iter([(occurrence,"AB123"),None]);r.scanner.take=lambda:next(queue,None)
        r.collect_barcode_scans()
        assert r.scan_fields=={"serial":"AB123"}
        calls.clear()
        if mismatch:
            with pytest.raises(RuntimeError,match="readback mismatch at D4002"):await r.action({"action":"barcode","occurrence":occurrence,"serial":"AB123"},"QA")
            assert not any(call[1]=="D902" for call in calls)
            return
        if adapter_mismatch:
            with pytest.raises(RuntimeError,match="readback mismatch"):await r.action({"action":"barcode","occurrence":occurrence,"serial":"AB123"},"QA")
            assert not any(call[1]=="D902" for call in calls)
            return
        await r.action({"action":"barcode","occurrence":occurrence,"serial":"AB123"},"QA")
        model_addr,program_addr=("D4000","D4002") if recipe_tags else ("D910","D912")
        assert calls==[("write","D7000",(0x4241,0x3231,0x0033,0)),("read","D7000",4),
                       ("write",model_addr,(0,0x4130)),("read",model_addr,2),
                       ("write",program_addr,(0,0x4040)),("read",program_addr,2)]+([("write","M600",(True,False,True)),("read","M600",3)] if adapters else [])+[("write","D902",(0,0x3F80)),("read","D902",2)]
        assert r.barcode==("AB123","","Model A")
        assert r.command_latch.status=="completed"
    asyncio.run(scenario())
    asyncio.run(scenario(recipe_tags=True))
    asyncio.run(scenario(recipe_tags=True,profile_download=True))
    asyncio.run(scenario(recipe_tags=True,mismatch=True))
    asyncio.run(scenario(recipe_tags=True,no_program=True))
    asyncio.run(scenario(recipe_tags=True,reject_mismatch=True))
    asyncio.run(scenario(adapters=True))
    asyncio.run(scenario(adapters=True,adapter_mismatch=True))


def test_recipe_alias_and_legacy_profile_excludes_selected_model_fields():
    from desktop.plc.real_slmp import RealPLC
    model=dict(sheet="Recipe",name="Model",address="D4000",type="real32",count=1,source="model_no")
    program=dict(sheet="Recipe",name="Program",address="D4002",type="real32",count=1,source="prg_no")
    extra=dict(sheet="Recipe",name="Other",address="D4004",type="real32",count=1,source="other")
    mapping={"blocks":{"telegram":{"array_address":"D100[1]","word_order":"low_first"}},"rows":[model,program]}
    events=plc_values(selection([row()],"Model A","Test 11"),mapping)
    assert bindings(mapping)["drive_program_no"]["source"]=="prg_no"
    assert not legacy_profile_required(mapping,events)
    # Multiple destinations are ambiguous even when they have different addresses.
    with pytest.raises(ValueError):plc_values(selection([row()],"Model A","Test 11"),{"rows":[model,program,{**program,"sheet":"PCWrite","address":"D5000","source":"drive_program_no"}]})
    mapping["rows"].append(extra)
    assert legacy_profile_required(mapping,events)
    plc=RealPLC(mapping)
    operations=plc.prepare({"profile":{"model_no":99,"prg_no":98,"other":7}},["profile"],events=events)+plc.prepare_events(events)
    assert [(group,transfer.address) for group,transfers in operations for transfer in transfers]==[("profile","D4004"),("model_no","D4000"),("drive_program_no","D4002")]
    assert [transfer.payload for _,transfers in operations for transfer in transfers]==[(0,0x40e0),(0,0x4130),(0,0x4040)]


def test_diagnostic_model_preview_uses_production_match_and_never_writes():
    from desktop.configuration.model_catalog import diagnostic_preview
    from desktop.plc.real_slmp import RealPLC
    from types import SimpleNamespace
    mapping={"blocks":{"telegram":{"array_address":"D100[1]","word_order":"low_first"}},"rows":[
        dict(sheet="PCWrite",name="Serial",address="D7000",type="string",count=8,source="serial"),
        dict(sheet="Recipe",name="Model",address="D4000",type="real32",count=1,source="model_no"),
        dict(sheet="Recipe",name="Program",address="D4002",type="real32",count=1,source="prg_no"),
        dict(sheet="PCWrite",name="ACK",address="D902",type="real32",count=1,source="pc_ack")]}
    plc=RealPLC(mapping)
    def forbidden(*args):raise AssertionError("Diagnostic must not access PLC")
    plc.wire=SimpleNamespace(write_block=forbidden,read_block=forbidden)
    value={"models":[{**row(),"preferred":"Test 11"}],"write_to_plc":True,"selected":None}
    barcode={"serial_start":2,"serial_length":2}
    preview=lambda serial,config=value,**kw:diagnostic_preview(config,serial,barcode,mapping,plc.prepare_events,**kw)
    p=preview("XXAB1")
    assert p["status"]=="matched" and p["master_key"]=="AB"
    assert p["model"]=="Model A" and p["model_no"]==11 and p["program"]=="Test 11" and p["program_value"]==3
    assert [(f["source"],f["address"],f["value"]) for f in p["fields"]]==[("serial","D7000","XXAB1"),("model_no","D4000",11),("drive_program_no","D4002",3),("pc_ack","D902",1)]
    assert p["fields"][2]["words"]==[0,0x4040]
    assert preview("XXAB1",ack_required=False)["fields"][-1]["source"]=="drive_program_no"
    rejected=preview("XXZZ1")
    assert rejected["status"]=="rejected" and rejected["master_key"]=="ZZ"
    assert [(f["source"],f["value"]) for f in rejected["fields"]]==[("serial","XXZZ1"),("model_no",-1)]
    assert rejected["fields"][-1]["words"]==[0,0xbf80]
    missing=preview("XXAB1",{**value,"models":[row()]})
    assert missing["status"]=="rejected" and missing["model"]=="Model A" and missing["program"] is None
    assert preview("XXAB1",{**value,"write_to_plc":False})["enabled"] is False
    assert preview("XXAB123456789")["status"]=="mapping_error"
    assert not getattr(plc,"write_history",[]) and plc.memory=={}


def test_manual_download_model_only_keeps_verification_and_no_barcode_ack():
    from desktop.plc.real_slmp import RealPLC
    model={**row(),"preferred":"Test 11","adapter_selection":[True,False]}
    mapping={"blocks":{},"rows":[
        {"sheet":"Recipe","name":"Model","source":"model_no","address":"D4000","type":"real32","count":1},
        {"sheet":"Recipe","name":"Program","source":"prg_no","address":"D4002","type":"real32","count":1},
        {"sheet":"PCWrite","name":"Adapters","source":"adapter_selection","address":"M1000","type":"boolean","count":2},
        {"sheet":"PCWrite","name":"ACK","source":"pc_ack","address":"D902","type":"real32","count":1}]}
    plc=RealPLC(mapping)
    selected=selection([model],"Model A",model["preferred"])
    events=plc_values(selected,mapping)
    receipts=asyncio.run(plc.download({},[],events))
    assert {r["group"] for r in receipts}=={"model_no","drive_program_no","adapter_selection"}
    assert all(r["verified"] for r in receipts)
    assert plc.memory["M",1000] is True and plc.memory["M",1001] is False
    assert ("D",902) not in plc.memory
