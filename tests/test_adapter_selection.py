from io import BytesIO
from openpyxl import Workbook
import pytest
from desktop.configuration.model_catalog import ModelCatalog, revision, selection, match_serial, plc_values, adapter_binding, adapter_mapping_error
from desktop.configuration.adapter_workbook import import_xlsx, template, save_template
from desktop.plc.plc_transactions import plan_writes

def model(name,pattern,number):
    return {"name":name,"model_no":number,"pattern":pattern,"match_mode":"master","programs":[{"label":"P1","value":1}],"preferred":None}

def mapping(count):
    return {"rows":[
        dict(sheet="PCWrite",name="Model",address="D910",type="real32",count=1,source="model_no"),
        dict(sheet="PCWrite",name="Program",address="D912",type="real32",count=1,source="drive_program_no"),
        dict(sheet="PCWrite",name="Adapters",address="M600",type="boolean",count=count,source="adapter_selection")]}

def test_model_adapter_choices_and_exact_wire_order(tmp_path):
    c=ModelCatalog(tmp_path)
    v=c.edit(revision(c.read()),[model("A","AA",1),model("B","BB",2)],True)
    v=c.import_adapters(revision(v),import_xlsx(template(["First","Second","Third"])))
    with pytest.raises(ValueError,match="Save the adapter"):match_serial(v,"AA")
    for name,bits in [("A",[True,False,True]),("B",[False,False,True])]:
        selected=selection(v["models"],name,"P1");selected["adapter_selection"]=bits
        v=c.select(v,selected)
    v=ModelCatalog(tmp_path).read()
    a=plc_values(match_serial(v,"AA"),mapping(3))
    b=plc_values(match_serial(v,"BB"),mapping(3))
    assert a["adapter_selection"]==[True,False,True] and b["adapter_selection"]==[False,False,True]
    field=mapping(3)["rows"][2]
    transfer=plan_writes([field],{"Adapters":a["adapter_selection"]},event=True)[0]
    assert transfer.address=="M600" and transfer.payload==(True,False,True)
    with pytest.raises(ValueError,match="count matching"):plc_values(match_serial(v,"AA"),mapping(2))
    with pytest.raises(ValueError,match="Map adapter_selection"):plc_values(match_serial(v,"AA"),{"rows":mapping(3)["rows"][:2]})
    # Reordering requires explicit confirmation of all model selections.
    v=c.import_adapters(revision(v),["Third","First","Second"])
    with pytest.raises(ValueError,match="Save the adapter"):match_serial(v,"AA")
    with pytest.raises(ValueError,match="Boolean checkboxes"):
        c.select(v,{**selection(v["models"],"A","P1"),"adapter_selection":[1,0,1]})

def test_single_adapter_and_workbook_validation(tmp_path):
    c=ModelCatalog(tmp_path);v=c.edit(revision(c.read()),[model("A","AA",1)],True)
    v=c.import_adapters(revision(v),["Only"])
    v=c.select(v,{**selection(v["models"],"A","P1"),"adapter_selection":[False]})
    assert plc_values(match_serial(v,"AA"),mapping(1))["adapter_selection"] is False
    with pytest.raises(ValueError,match="Duplicate"):import_xlsx(template(["A","a"]))
    book=Workbook();book.active.append(["Adapter Name"]);book.active.append(["A"]);book.active.append([None]);book.active.append(["B"])
    out=BytesIO();book.save(out);book.close()
    with pytest.raises(ValueError,match="Blank rows"):import_xlsx(out.getvalue())

def test_adapter_readback_stops_before_ack():
    import asyncio
    from types import SimpleNamespace
    from desktop.plc.real_slmp import RealPLC
    config=mapping(3)
    config["blocks"]={}
    config["rows"].append(dict(sheet="PCWrite",name="ACK",address="D902",type="real32",count=1,source="pc_ack"))
    for mismatch in (False,True):
        plc=RealPLC(config)
        memory={};writes=[]
        async def write(addr,payload):
            writes.append(addr);memory[addr]=tuple(payload)
        async def read(addr,count):
            return (False,False,False) if mismatch and addr=="M600" else memory[addr]
        plc.wire=SimpleNamespace(write_block=write,read_block=read)
        events=plc_values({"model_no":1,"program_value":2,"adapter_selection":[True,False,True]},config)
        events["pc_ack"]=1
        if mismatch:
            with pytest.raises(RuntimeError,match="readback mismatch at M600"):asyncio.run(plc.events(events))
            assert writes==["D910","D912","M600"]
        else:
            asyncio.run(plc.events(events))
            assert writes==["D910","D912","M600","D902"]
            assert memory["M600"]==(True,False,True)

def test_save_adapter_template_without_overwriting(tmp_path):
    folder=tmp_path/"adapter-exports"
    blank=save_template(folder)
    assert blank.name=="Adapter_Master.xlsx"
    from openpyxl import load_workbook
    book=load_workbook(blank)
    assert book.active["A1"].value=="Adapter Name" and book.active.max_row==1
    book.close()
    original=blank.read_bytes()
    second=save_template(folder,["Front","Rear"])
    assert second.name=="Adapter_Master_2.xlsx"
    assert import_xlsx(second.read_bytes())==["Front","Rear"]
    assert blank.read_bytes()==original


def test_m861_six_adapter_active_mapping_and_payload():
    from desktop.plc.real_slmp import RealPLC
    config=mapping(6)
    config["blocks"]={}
    config["rows"][2]["address"]="M861"
    plc=RealPLC(config)
    assert adapter_binding(plc.mapping)=={
        "address":"M861","type":"boolean","count":6,"source":"adapter_selection"}
    assert adapter_mapping_error(plc.mapping,6) is None
    bits=[True,False,False,True,False,False]
    values=plc_values({"model_no":1,"program_value":2,"adapter_selection":bits},plc.mapping)
    transfer=plan_writes([plc.mapping["rows"][2]],{"Adapters":values["adapter_selection"]},event=True)[0]
    assert transfer.address=="M861" and transfer.payload==tuple(bits)
    assert "Active M861 Boolean[6]; expected 5 adapters" in adapter_mapping_error(plc.mapping,5)
    with pytest.raises(ValueError,match=r"Active M861 Boolean\[6\]; expected 5"):
        plc_values({"model_no":1,"program_value":2,"adapter_selection":bits[:5]},plc.mapping)
    missing={"rows":config["rows"][:2]}
    assert "No adapter_selection binding in the active PLC map" in adapter_mapping_error(missing,6)


@pytest.mark.parametrize("address",["M750","M861"])
@pytest.mark.parametrize("source",["adapter_selection "," adapter_selection","ADAPTER_SELECTION","adapter_selection\u00a0"])
def test_legacy_adapter_source_normalized_for_catalog_and_verified_write(tmp_path,address,source):
    import asyncio
    import json
    from types import SimpleNamespace
    from desktop.plc.tag_editor import MappingDraft
    from desktop.plc.real_slmp import RealPLC
    config=mapping(6)
    config["blocks"]={}
    config["rows"][2].update(address=address,source=source)
    path=tmp_path/"real-active-map.json"
    path.write_text(json.dumps(config),encoding="utf8")
    draft=MappingDraft(path,{},partial=True)
    loaded=draft.load()
    assert loaded["rows"][2]["source"]=="adapter_selection"
    assert config["rows"][2]["source"]==source
    draft.save(config)
    assert json.loads(path.read_text())["rows"][2]["source"]=="adapter_selection"
    plc=RealPLC(config)
    assert adapter_binding(plc.mapping)["address"]==address
    bits=[True,False,False,True,False,False]
    events=plc_values({"model_no":1,"program_value":2,"adapter_selection":bits},plc.mapping)
    memory={};writes=[]
    async def write(addr,payload):
        writes.append(addr);memory[addr]=tuple(payload)
    async def read(addr,count):
        return memory[addr]
    plc.wire=SimpleNamespace(write_block=write,read_block=read)
    asyncio.run(plc.events(events))
    assert writes==["D910","D912",address]
    assert memory[address]==tuple(bits)


def test_normalization_preserves_duplicate_and_address_validation():
    from desktop.plc.real_slmp import RealPLC
    config=mapping(6)
    config["blocks"]={}
    config["rows"][2].update(address="M750",source="adapter_selection ")
    config["rows"].append(dict(config["rows"][2],name="Duplicate",address="M861",source="adapter_selection"))
    with pytest.raises(ValueError,match="Duplicate PC write binding"):
        RealPLC(config)
    config["rows"].pop()
    config["rows"][2].update(address="D750",type="uint16")
    with pytest.raises(ValueError,match="adapter_selection requires an M Boolean"):
        RealPLC(config)
