from desktop.tag_workbook import export_tags,import_tags
from desktop.workflow import choose_recipe
from desktop.settings import Settings
from desktop.store import Store
from desktop.resources import ResourceMonitor

def test_workbook_roundtrip():
    rows=[{"sheet":"Telegram","name":"speed","address":"SIM.speed","type":"real","count":1,"source":"speed"},{"sheet":"Recipe","name":"profile","address":"SIM.profile","type":"integer","count":2,"source":"profile"}]
    assert import_tags(export_tags(rows))==rows

def test_serial_extraction(tmp_path):
    s=Settings(tmp_path)
    s.value["barcode"].update(scan_order="serial",serial_start=2,serial_length=2,mapping={"AB":"DEMO"})
    assert choose_recipe(s.value,"00AB123","")=="DEMO"

def test_operator_and_resources(tmp_path):
    s=Store(tmp_path/"db.sqlite")
    assert s.register("1","001","P","M","Tester","B")["operator"]=="Tester"
    s.close()
    assert ResourceMonitor(tmp_path).read()["disk_total"]>0
