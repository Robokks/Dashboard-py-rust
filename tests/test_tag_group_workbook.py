from copy import deepcopy
from io import BytesIO
from openpyxl import Workbook
import pytest
from desktop.plc.tag_group_workbook import export_group, import_group, parse_group
from desktop.plc.tag_editor import GROUPS
from desktop.plc.tag_workbook import SHEETS

def workbook(headers, rows, title="Report"):
    book=Workbook();ws=book.active;ws.title=title;ws.append(headers)
    for row in rows:ws.append(row)
    out=BytesIO();book.save(out);book.close();return out.getvalue()

def tag(group,name,addr,kind="real32",source=""):
    return {"sheet":group,"name":name,"type":kind,"count":1,"source":source,"address":addr}

def test_report_import_only_updates_selected_tab():
    other=tag("Calibration","A","D100")
    old={"blocks":{},"rows":[other,tag("Report","old","D2100")]}
    original=deepcopy(old)
    names=["RP_OVERALL RESULT","RP_LH PRSSING LOAD","RP_RH PRESSING LOAD","RP_LH PRESSING RESULT","RP_RH PRESSING RESULT","RP_LH PRESSING DISTANCE","RP_RH PRESSING DISTANCE","RP_LH PRESSING DISTANCE RESULT","RP_RH PRESSING DISTANCE RESULT"]
    data=workbook(["Tag name","PLC address","Data type","Count"],[[n,"D"+str(2160+i*2),"REAL",1] for i,n in enumerate(names)])
    result=import_group(data,"hardware","Report",old,"replace")
    assert old==original and result["total"]==9
    assert result["value"]["rows"][0]==other
    assert [r["source"] for r in result["value"]["rows"][1:]]==["overall_result","lh_press_load","rh_press_load","lh_result","rh_result","lh_press_position","rh_press_position","lh_position_result","rh_position_result"]
    exported=export_group(result["value"],"hardware","Report")
    assert import_group(exported,"hardware","Report",old,"replace")["value"]==result["value"]

def test_merge_and_invalid_input_does_not_modify_draft():
    old={"blocks":{},"rows":[tag("Report","A","D100"),tag("Report","B","D102"),tag("Recipe","M","D300")]}
    saved=deepcopy(old)
    data=workbook(["name","address","type","count","source"],[["A","D110","real32",1,""],["C","D112","real32",1,""]])
    result=import_group(data,"hardware","Report",old,"merge")["value"]
    assert old==saved
    assert {r["name"]:r["address"] for r in result["rows"] if r["sheet"]=="Report"}=={"A":"D110","B":"D102","C":"D112"}
    with pytest.raises(ValueError):import_group(workbook(["name","address","type"],[["A","D100","wrong"]]),"hardware","Report",old,"replace")
    with pytest.raises(ValueError):import_group(workbook(["name","address","type"],[["A","D100","real32"],["a","D102","real32"]]),"hardware","Report",old,"replace")
    with pytest.raises(ValueError,match="Overlapping Report"):
        import_group(workbook(["name","address","type"],[["A","D100","real32"],["B","D101","real32"]]),"hardware","Report",old,"replace")
    assert old==saved

def test_array_roundtrip_preserves_unrelated_blocks():
    value={"blocks":{"telegram":{"array_address":"D1600[20]","word_order":"low_first"},"fault":{"array_address":"D1500[10]","word_order":"low_first"}},
           "rows":[{"sheet":"Telegram","name":"step","type":"int16","count":1,"source":"step","index":0},
                   {"sheet":"Fault","name":"faults","type":"int16","count":10,"source":"faults","index":0}]}
    data=export_group(value,"hardware","Telegram")
    result=import_group(data,"hardware","Telegram",value,"replace")["value"]
    assert result["blocks"]==value["blocks"]
    assert sorted(result["rows"],key=lambda r:r["sheet"])==sorted(value["rows"],key=lambda r:r["sheet"])
    changed=deepcopy(value);changed["blocks"]["telegram"]["array_address"]="D1700[20]"
    with pytest.raises(ValueError):import_group(export_group(changed,"hardware","Telegram"),"hardware","Telegram",value,"merge")

@pytest.mark.parametrize("group",SHEETS)
def test_simulator_each_tab_roundtrip(group):
    row=tag(group,"A","SIM.A","real","a")
    other=tag(next(s for s in SHEETS if s!=group),"B","SIM.B","real","b")
    value=[row,other]
    exported=export_group(value,"simulator",group)
    assert import_group(exported,"simulator",group,value,"replace")["value"]==[other,row]

@pytest.mark.parametrize("group",GROUPS)
def test_hardware_each_tab_roundtrip(group):
    base={"blocks":{},"rows":[tag(group,"A","D100")]}
    r=base["rows"][0]
    if group in ("Telegram","Fault","AI","AO","DI","DO"):
        key=group.lower()
        base["blocks"][key]={"array_address":"M100[20]"} if group in ("DI","DO") else {"array_address":"D1600[20]","word_order":"low_first"}
        r.pop("address");r["index"]=0
        if group in ("DI","DO"):r["type"]="boolean"
        if group=="Fault":r.update(name="faults",type="int16",count=20,source="faults")
    assert import_group(export_group(base,"hardware",group),"hardware",group,base,"replace")["value"]==base
