from types import SimpleNamespace
import asyncio
import pytest
from desktop.configuration.model_catalog import ModelCatalog,revision,selection,match_serial,plc_values,bindings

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
    async def scenario():
        r=Runtime.__new__(Runtime)
        r.lock=asyncio.Lock();r.real=True;r.virtual=True;r.error=None;r.session="qa"
        r.command_latch=PLCResetCommand();r.pending_ack=None;r.transfer_receipts=[]
        r.settings=SimpleNamespace(value={"barcode":{"scanner_enabled":True,"scan_order":"serial","profile_download":False,"combined_timestamp":False,"serial_start":0,"serial_length":2},"popups":[]})
        r.sequence_actor="QA";r.sequence_operator=None;r.test=None;r.barcode=None;r.recipe=None;r.sim_writes={};r.audit=SimpleNamespace(add=lambda *args:None)
        r.telegram={"connected":True,"sequence_on":True,"bench_status":1,"faults":[-1],"pc_command":1}
        r.require_healthy_read=lambda:None;r.fault_feedback_good=lambda:True
        r.transport=SimpleNamespace(broken=False);r.popup_manager=PopupManager();r.scan_key=None;r.scanner=SimpleNamespace(generation=None)
        r.models=ModelCatalog(tmp_path)
        v=r.models.edit(revision(r.models.read()),[row()],True);r.models.select(v,selection(v["models"],"Model A","Test 11"))
        r.sim_plc=RealPLC({"blocks":{"telegram":{"array_address":"D100[1]","word_order":"low_first"}},"rows":[
            dict(sheet="Telegram",name="Command",index=0,type="uint16",count=1,source="pc_command_no_id"),
            dict(sheet="PCWrite",name="Serial",address="D7000",type="string",count=8,source="serial"),
            dict(sheet="PCWrite",name="Model",address="D910",type="real32",count=1,source="model_no"),
            dict(sheet="PCWrite",name="Program",address="D912",type="real32",count=1,source="drive_program_no"),
            dict(sheet="PCWrite",name="PC ACK",address="D902",type="real32",count=1,source="pc_ack")]})
        memory={};calls=[]
        async def write(addr,payload):
            calls.append(("write",addr,tuple(payload)));memory[addr]=tuple(payload)
        async def read(addr,count):
            calls.append(("read",addr,count));return memory[addr]
        r.sim_plc.wire=SimpleNamespace(write_block=write,read_block=read)
        r.command_latch.observe(True,0);r.command_latch.observe(True,1);r.observe_prompts(r.telegram)
        occurrence=r.barcode_occurrence
        with pytest.raises(ValueError,match="No model"):await r.action({"action":"barcode","occurrence":occurrence,"serial":"ZZ123"},"QA")
        assert calls==[] and r.command_latch.pending(1)
        await r.action({"action":"barcode","occurrence":occurrence,"serial":"AB123"},"QA")
        assert calls==[("write","D7000",(0x4241,0x3231,0x0033,0)),("read","D7000",4),
                       ("write","D910",(0,0x4130)),("read","D910",2),
                       ("write","D912",(0,0x4040)),("read","D912",2),
                       ("write","D902",(0,0x3F80)),("read","D902",2)]
        assert r.barcode==("AB123","","Model A")
        assert r.command_latch.status=="completed"
    asyncio.run(scenario())
