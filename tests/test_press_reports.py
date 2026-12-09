from datetime import date
from io import BytesIO
from openpyxl import load_workbook
import pytest
from desktop.recording import press_reports as p,report_exports as e
from desktop.storage.store import Store

def test_nlp_filters_actions():
    today=date(2026,12,9)
    q=p.interpret("Export yesterday's shift B NOT OK reports to Excel and PDF",today=today)
    assert q["filters"]=={"from_date":"2026-12-08","to_date":"2026-12-08","shift":"B","result":"NOT OK"}
    assert q["actions"]==["xlsx","pdf"]
    q=p.interpret("Print last month model-wise summary",today=today)
    assert q["mode"]=="summary" and q["filters"]=={"from_date":"2026-11-01","to_date":"2026-11-30","group_by":"model"}
    assert q["actions"]==["print"]
    q=p.interpret("Export the same report to PDF",q,today)
    assert q["reuse"] and q["mode"]=="summary" and q["actions"]==["pdf"]
    assert p.interpret("Find serial BP000125")["filters"]=={"serial":"BP000125"}
    with pytest.raises(ValueError):p.filters({"lsl":20,"usl":10})
    with pytest.raises(ValueError):p.filters({"sql":"DROP TABLE master"})

def test_inspection_missing_result_and_source_mapping():
    d={"general":{"started":"2026-12-08T19:00:00+00:00","ended":"2026-12-08T19:00:30+00:00","serial":"001"},"report":[{"lh_servo_position":999,"report_data":{"LH measured":12.5},"report_sources":{"lh_press_position":12.5,"lh_result":1,"rh_result":0}}]}
    r=p.inspection(d)
    assert r["started"].startswith("2026-12-09T00:30")
    assert r["cycle_seconds"]==30
    assert r["lh_press_position"]==12.5 and r["rh_press_position"] is None
    assert r["lh_result"]=="OK" and r["rh_result"]=="NOT OK" and r["overall_result"]=="Not available"
    d["general"]["ended"]=None
    assert p.inspection(d)["overall_result"]=="Incomplete"
    assert p.capture({"LH measured":12.5},{"rows":[{"sheet":"Report","name":"LH measured","source":"lh_press_position"}]})=={"lh_press_position":12.5}

def test_spc_summary_excel_pdf(tmp_path):
    store=Store(tmp_path/"sim.sqlite")
    try:
        for i,v in enumerate((10.,11.,12.,11.)):
            row=store.register("test"+str(i),"BP"+str(i),"P","M","operator1","B")
            store.report("report"+str(i),row["id"],{"report_sources":{"lh_press_position":v,"rh_press_position":v+.5,"lh_press_load":1000+v,"rh_press_load":1001+v,"lh_result":1,"rh_result":int(i!=3),"overall_result":int(i!=3)}})
            store.end(row["id"])
        rows=p.query(store,{"model":"m","shift":"b"})
        assert len(rows)==4
        assert len(p.query(store,{"result":"NOT OK"}))==1
        f={"group_by":"shift","metric":"lh_press_position","lsl":8,"usl":14}
        s=p.summary(rows,f)
        assert s["counts"]["ok"]==3 and s["counts"]["nok"]==1 and s["counts"]["pass_rate"]==75
        m=s["measurements"]["lh_press_position"]
        assert m["n"]==4 and m["mean"]==11
        assert m["ucl"]==pytest.approx(11+3/1.128) and m["lcl"]==pytest.approx(11-3/1.128)
        assert m["cp"]==pytest.approx(1.128)
        assert s["measurements"]["rh_press_position"]["cp"] is None
        book=load_workbook(BytesIO(e.export_excel(rows,"summary",f)))
        assert "Production" in book.sheetnames and "lh_press_position" not in book.sheetnames
        spc_book=load_workbook(BytesIO(e.export_excel(rows,"spc",f)))
        assert "Measurement stats" in spc_book.sheetnames and "Production" not in spc_book.sheetnames
        assert len(book["Production"]._charts)==1 and len(spc_book["lh_press_position"]._charts)==1
        assert e.export_pdf(rows,"summary",f).startswith(b"%PDF")
        assert e.export_pdf(rows,"spc",f).startswith(b"%PDF")
        assert e.export_pdf(rows[:1],"reports",{}).startswith(b"%PDF")
        assert e.export_pdf(rows,"reports",{}).startswith(b"%PDF")
        assert e.export_pdf([],"summary",{}).startswith(b"%PDF")
    finally:store.close()

def test_ist_date_boundary(tmp_path):
    store=Store(tmp_path/"sim.sqlite")
    try:
        a=store.register("a","A","P","M")
        b=store.register("b","B","P","M")
        with store.db:
            store.db.execute("UPDATE master SET started=? WHERE id=?",("2026-12-08T18:29:59+00:00",a["id"]))
            store.db.execute("UPDATE master SET started=? WHERE id=?",("2026-12-08T18:30:00+00:00",b["id"]))
        assert [x["serial"] for x in p.query(store,{"from_date":"2026-12-09","to_date":"2026-12-09"})]==["B"]
    finally:store.close()


def test_demo_data_isolated_and_filtered(tmp_path):
    store=Store(tmp_path/"sim.sqlite")
    try:
        rows=p.demo_rows({})
        assert len(rows)==90 and len(p.demo_rows({"model":"DEMO-MODEL-1"}))==30
        assert all(r["id"].startswith("demo-") for r in rows)
        assert p.query(store,{})==[]
        assert e.export_pdf(rows,"summary",{"demo_data":"SYNTHETIC - NOT FOR PRODUCTION"}).startswith(b"%PDF")
        assert e.export_excel(rows,"summary",{"demo_data":"SYNTHETIC - NOT FOR PRODUCTION"}).startswith(b"PK")
    finally:store.close()


def test_spc_nlp_mode():
    q=p.interpret("Export yesterday LH press load SPC to Excel and PDF",today=date(2026,12,9))
    assert q["mode"]=="spc" and q["filters"]["metric"]=="lh_press_load"
    assert q["actions"]==["xlsx","pdf"]
    assert p.interpret("Print current SPC",q)["mode"]=="spc"


def test_branded_inspection_export():
    rows=p.demo_rows({"serial":"DEMO-0015"})
    book=load_workbook(BytesIO(e.export_excel(rows,"reports",{"demo_data":"SYNTHETIC"})))
    ws=book["Test Report"]
    assert book.sheetnames[0]=="Test Report"
    assert ws["C1"].value=="Bearing Press Test Report"
    assert len(ws._images)==1
    assert ws["C7"].value=="DEMO-0015"
    assert ws["E15"].value==rows[0]["lh_press_position"]
    assert ws["E19"].value==rows[0]["overall_result"]
    assert ws.page_setup.orientation=="portrait"
    assert ws["A4"].value.startswith("DEMO DATA")
    assert e.LOGO.is_file()
    assert e.export_pdf(rows,"reports",{"demo_data":"SYNTHETIC"}).startswith(b"%PDF")
    assert e.export_pdf(p.demo_rows({})[:2],"reports",{}).startswith(b"%PDF")
