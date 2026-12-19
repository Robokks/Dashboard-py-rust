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
    d={"general":{"started":"2026-12-08T19:00:00+00:00","ended":"2026-12-08T19:00:30+00:00","serial":"001"},"report":[{"lh_servo_position":999,"report_data":{"LH measured":12.5},"report_sources":{"lh_press_position":12.5,"lh_result":1,"rh_result":2}}]}
    r=p.inspection(d)
    assert r["started"].startswith("2026-12-09T00:30")
    assert r["cycle_seconds"]==30
    assert r["lh_press_position"]==12.5 and r["rh_press_position"] is None
    assert r["lh_result"]=="OK" and r["rh_result"]=="NOT OK" and r["overall_result"]=="Not available"
    d["general"]["ended"]=None
    assert p.inspection(d)["overall_result"]=="Incomplete"
    assert p.capture({"LH measured":12.5},{"rows":[{"sheet":"Report","name":"LH measured","source":"lh_press_position"}]})=={"lh_press_position":12.5}

@pytest.mark.parametrize("code,expected",[(0,"Not tested"),(1,"OK"),(2,"NOT OK"),(0.0,"Not tested"),(1.0,"OK"),(2.0,"NOT OK"),(3,"Not available"),(None,"Not available"),("Not tested","Not tested")])
def test_plc_result_codes(code,expected):
    detail={"general":{"started":"2026-12-08T19:00:00+00:00","ended":"2026-12-08T19:00:30+00:00"},
            "report":[{"report_sources":{"overall_result":code,"lh_result":code,"rh_result":code,"lh_press_load_result":code}}]}
    row=p.inspection(detail)
    assert row["overall_result"]==row["lh_result"]==row["rh_result"]==expected
    assert row["parameter_evidence"]["lh_press_load"]["feedback"]==expected
    assert row["datalog_received"]
    if expected=="Not tested":
        assert p.counts([row])["not_tested"]==1
        assert p.counts([row])["nok"]==0
    if expected=="NOT OK":
        assert p.counts([row])["nok"]==1

def test_spc_summary_excel_pdf(tmp_path):
    store=Store(tmp_path/"sim.sqlite")
    try:
        for i,v in enumerate((10.,11.,12.,11.)):
            row=store.register("test"+str(i),"BP"+str(i),"P","M","operator1","B")
            store.report("report"+str(i),row["id"],{"report_sources":{"lh_press_position":v,"rh_press_position":v+.5,"lh_press_load":1000+v,"rh_press_load":1001+v,"lh_result":1,"rh_result":1 if i!=3 else 2,"overall_result":1 if i!=3 else 2}})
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
        assert len(rows)==315 and len(p.demo_rows({"model":"DEMO-MODEL-1"}))==105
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
    assert ws["A15"].value=="Press position (mm)"
    assert ws["A16"].value=="Load (N)"
    assert ws["A17"].value=="Result"
    assert ws.page_setup.orientation=="portrait"
    assert ws["A4"].value.startswith("DEMO DATA")
    assert e.LOGO.is_file()
    assert e.export_pdf(rows,"reports",{"demo_data":"SYNTHETIC"}).startswith(b"%PDF")
    assert e.export_pdf(p.demo_rows({})[:2],"reports",{}).startswith(b"%PDF")


def test_advanced_nlp_and_demo_search():
    from datetime import datetime,timedelta
    today=date(2026,12,9)
    q=p.interpret("Generate graph shift-wise between 01/12/2026 and 09/12/2026 include shifts A and B exclude model X",today=today)
    assert q["mode"]=="summary"
    assert q["filters"]=={"presentation":"graph","from_date":"2026-12-01","to_date":"2026-12-09","include_shift":["A","B"],"exclude_model":["X"],"group_by":"shift"}
    q=p.interpret("Generate table yesterday exclude NOT OK",today=today)
    assert q["filters"]=={"presentation":"table","from_date":"2026-12-08","to_date":"2026-12-08","exclude_result":["NOT OK"]}
    assert p.interpret("Show today or yesterday",today=today)["filters"]["include_date"]==["2026-12-09","2026-12-08"]
    assert p.interpret("Show reports on 09-Dec-2026 shift C",today=today)["filters"]["shift"]=="C"
    rows=p.demo_rows({});now=datetime.now(p.IST)
    assert min(r["started"][:10] for r in rows)==(now.date()-timedelta(days=20)).isoformat()
    assert max(r["started"][:10] for r in rows)==now.date().isoformat()
    assert all(datetime.fromisoformat(r["ended"])<=now for r in rows)
    f=p.interpret("Generate graph last week include shifts A and B exclude model DEMO-MODEL-2 exclude NOT OK",today=now.date())["filters"]
    subset=p.demo_rows(f)
    assert all(r["shift"] in ("A","B") and r["model"]!="DEMO-MODEL-2" and r["overall_result"]!="NOT OK" for r in subset)
    assert e.export_excel(subset,"summary",f).startswith(b"PK")
    assert e.export_pdf(subset,"summary",f).startswith(b"%PDF")
    with pytest.raises(ValueError):p.filters({"exclude_shift":"A"})
    with pytest.raises(ValueError):p.interpret("Show reports between 31/02/2026 and 09/12/2026",today=today)


def test_nlp_action_words_and_date_connectors():
    today=date(2026,12,9)
    assert p.interpret("Find serial 001 and export PDF",today=today)["filters"]=={"serial":"001"}
    q=p.interpret("Show from 01/12/2026 to 09/12/2026 shift A or B",today=today)
    assert q["filters"]=={"from_date":"2026-12-01","to_date":"2026-12-09","include_shift":["A","B"]}
    assert p.interpret("Generate graph pass rate by shift",today=today)["filters"]=={"presentation":"graph","group_by":"shift"}
    with pytest.raises(ValueError):p.interpret("Show between yesterday",today=today)


def test_nlp_preserves_active_page_and_explicit_navigation():
    today=date(2026,12,9)
    ctx={"mode":"summary","filters":{"group_by":"shift","presentation":"both","from_date":"2026-12-01","to_date":"2026-12-09"}}
    q=p.interpret("Show yesterday shift A",ctx,today)
    assert q["mode"]=="summary" and q["filters"]["shift"]=="A"
    assert q["filters"]["from_date"]==q["filters"]["to_date"]=="2026-12-08"
    assert q["filters"]["group_by"]=="shift"
    assert p.interpret("Find serial DEMO-0015",ctx,today)["mode"]=="summary"
    assert p.interpret("View individual report serial DEMO-0015",ctx,today)["mode"]=="reports"
    assert p.interpret("Show LH position SPC",ctx,today)["mode"]=="spc"
    assert p.interpret("Export PDF",ctx,today)["reuse"]
    assert p.interpret("Export PDF",ctx,today)["filters"]==ctx["filters"]
    assert p.interpret("Generate table",ctx,today)["filters"]["from_date"]=="2026-12-01"
    spc={"mode":"spc","filters":{"metric":"lh_press_load","lsl":12000,"usl":13000}}
    q=p.interpret("Show yesterday shift B",spc,today)
    assert q["mode"]=="spc" and q["filters"]["metric"]=="lh_press_load" and q["filters"]["lsl"]==12000
    assert p.interpret("Show summary",spc,today)["mode"]=="summary"


@pytest.mark.parametrize("command,shift",[
    ("today B shift summary report","B"),
    ("today A shift report","A"),
    ("yesterday C shift","C"),
    ("today shift b","b"),
])
def test_real_user_shift_word_order(command,shift):
    from datetime import datetime
    today=datetime.now(p.IST).date()
    ctx={"mode":"summary","filters":{}}
    parsed=p.interpret(command,ctx,today)
    assert parsed["mode"]=="summary"
    assert parsed["filters"]["shift"].upper()==shift.upper()
    actual=p.demo_rows(parsed["filters"])
    expected=[r for r in p.demo_rows({}) if r["shift"].upper()==shift.upper() and r["started"][:10]==parsed["filters"]["from_date"]]
    assert {r["id"] for r in actual}=={r["id"] for r in expected}

def test_shift_list_reverse_order_and_literal_identifier():
    q=p.interpret("today A and B shifts summary",today=date(2026,12,9))
    assert q["filters"]["include_shift"]==["A","B"]
    assert p.interpret('Find model "M shift B"')["filters"]=={"model":"M shift B"}


def test_master_without_datalog_is_not_tested(tmp_path):
    store=Store(tmp_path/"missing_capture.sqlite")
    try:
        closed=store.register("closed","NO-DATA","P","M")
        store.end(closed["id"])
        active=store.register("active","ACTIVE","P","M")
        tested=store.register("tested","TESTED","P","M")
        store.report("final",tested["id"],{"report_sources":{"overall_result":"OK","lh_press_load":12500}})
        store.end(tested["id"])
        unknown=store.register("unknown","UNKNOWN","P","M")
        store.report("unknown-final",unknown["id"],{"speed":10})
        store.end(unknown["id"])
        rows=p.query(store,{})
        by_serial={r["serial"]:r for r in rows}
        assert by_serial["NO-DATA"]["overall_result"]=="Not tested"
        assert by_serial["NO-DATA"]["cycle_seconds"] is None
        assert by_serial["NO-DATA"]["lh_press_load"] is None
        assert not by_serial["NO-DATA"]["datalog_received"]
        assert by_serial["ACTIVE"]["overall_result"]=="Incomplete"
        assert by_serial["UNKNOWN"]["overall_result"]=="Not available"
        assert by_serial["TESTED"]["overall_result"]=="OK"
        s=p.summary(rows,{})
        assert s["counts"]=={"total":4,"ok":1,"nok":0,"unknown":1,"incomplete":1,"not_tested":1,"tested":2,"pass_rate":100.0}
        assert s["measurements"]["lh_press_load"]["n"]==1
        for command in ("Show not tested reports","Show aborted reports","Show no datalog reports"):
            f=p.interpret(command)["filters"]
            assert f["result"]=="Not tested"
            assert [r["serial"] for r in p.query(store,f)]==["NO-DATA"]
        book=load_workbook(BytesIO(e.export_excel(rows,"summary",{})))
        assert "Not tested" in [c.value for c in book["Production"][5]]
        assert e.export_pdf(rows,"summary",{}).startswith(b"%PDF")
        assert e.export_pdf([by_serial["NO-DATA"]],"reports",{}).startswith(b"%PDF")
    finally:store.close()

def test_demo_contains_not_tested():
    rows=p.demo_rows({})
    s=p.summary(rows,{})
    assert len(rows)==315 and s["counts"]["not_tested"]>0
    assert sum(s["counts"][k] for k in ("ok","nok","unknown","incomplete","not_tested"))==315
    assert all(r["cycle_seconds"] is None for r in rows if r["overall_result"]=="Not tested")

@pytest.mark.parametrize("command",["today all shifts","all shifts today","today shift all","today every shift","today all shift summary report"])
def test_today_all_shifts(command):
    from datetime import datetime
    today=datetime.now(p.IST).date()
    ctx={"mode":"summary","filters":{"shift":"B","exclude_shift":["C"]}}
    parsed=p.interpret(command,ctx,today)
    assert parsed["mode"]=="summary"
    assert parsed["filters"]=={"from_date":today.isoformat(),"to_date":today.isoformat()}
    actual=p.demo_rows(parsed["filters"])
    expected=[r for r in p.demo_rows({}) if r["started"][:10]==today.isoformat()]
    assert {r["id"] for r in actual}=={r["id"] for r in expected}


def test_compound_date_shift_operator_and_numeric():
    today=date(2026,12,9)
    q=p.interpret("yesterday C shift today A operator name Demo operator 1",{"mode":"summary"},today)
    assert q["filters"]["operator"]=="Demo operator 1"
    assert q["filters"]["date_shift_pairs"]==[{"date":"2026-12-08","shift":"C"},{"date":"2026-12-09","shift":"A"}]
    q=p.interpret("today all shifts cycle time greater than 30 seconds and LH load between 12 and 13 kN",{"mode":"summary"},today)
    assert q["filters"]["measure_groups"]==[[{"field":"cycle_seconds","op":"gt","value":30},{"field":"lh_press_load","op":"ge","value":12000},{"field":"lh_press_load","op":"le","value":13000}]]
    assert "shift" not in q["filters"]
    all_rows=p.demo_rows({})
    f=p.interpret("LH distance above 125.5 mm or RH load less than 12250 N")["filters"]
    actual=p.demo_rows(f)
    expected=[r for r in all_rows if (r["lh_press_position"] is not None and r["lh_press_position"]>125.5) or (r["rh_press_load"] is not None and r["rh_press_load"]<12250)]
    assert {r["id"] for r in actual}=={r["id"] for r in expected}
    assert e.export_excel(actual,"summary",f).startswith(b"PK")
    with pytest.raises(ValueError):p.interpret("LH load between 13 and 12 kN")
    with pytest.raises(ValueError):p.filters({"measure_groups":[[{"field":"sql","op":"eq","value":1}]]})


def test_failure_analysis_evidence_and_missing_cause(tmp_path):
    store=Store(tmp_path/"failure_evidence.sqlite")
    try:
        for idx,values in enumerate([
            {"overall_result":"NOT OK","lh_result":"NOT OK","lh_press_load":13500,"lh_press_load_result":"NOT OK","lh_press_load_usl":13000},
            {"overall_result":"NOT OK","rh_result":"NOT OK","rh_press_position":126.5,"rh_press_position_usl":126},
            {"overall_result":"NOT OK","lh_result":"NOT OK","lh_press_position":125.2},
            {"overall_result":"OK","lh_press_load":12400,"lh_press_load_result":"OK","lh_press_load_usl":13000},
            None]):
            master=store.register("test"+str(idx),"S"+str(idx),"P","M","Operator","A")
            if values is not None:store.report("final"+str(idx),master["id"],{"report_sources":values})
            store.end(master["id"])
        f=p.interpret("failure report with trend graph what parameter failed",{"mode":"summary"})["filters"]
        assert f=={"analysis":"failure","presentation":"both"}
        rows=p.query(store,f);a=p.summary(rows,f)["failure"]
        ms={m["key"]:m for m in a["parameters"]}
        assert a["overall_nok"]==3
        assert ms["lh_press_load"]["confirmed"]==1 and ms["lh_press_load"]["outside"]==1
        assert ms["rh_press_position"]["confirmed"]==0 and ms["rh_press_position"]["outside"]==1
        assert ms["lh_press_position"]["confirmed"]==0 and ms["lh_press_position"]["assessed"]==0
        assert [r["serial"] for r in a["unidentified"]]==["S2"]
        assert {r["serial"] for r in a["events"]}=={"S0","S1"}
        assert len(ms["lh_press_load"]["points"])==2
        book=load_workbook(BytesIO(e.export_excel(rows,"summary",f)))
        assert "Failure evidence" in book.sheetnames and "Cause not recorded" in book.sheetnames
        assert len(book["Trend lh_press_load"]._charts)==1
        assert e.export_pdf(rows,"summary",f).startswith(b"%PDF")
        assert e.export_pdf([],"summary",f).startswith(b"%PDF")
        with pytest.raises(ValueError):p.filters({"failure_metric":"sql"})
    finally:store.close()

def test_failure_nlp_uses_summary_and_existing_selection():
    today=date(2026,12,9)
    q=p.interpret("Generate failure trend for LH load last week",{"mode":"summary"},today)
    assert q["mode"]=="summary"
    assert q["filters"]["analysis"]=="failure" and q["filters"]["failure_metric"]=="lh_press_load"
    assert q["filters"]["from_date"]=="2026-11-30" and q["filters"]["to_date"]=="2026-12-06"
    ctx={"mode":"summary","filters":{"from_date":"2026-12-01","to_date":"2026-12-09","shift":"A"}}
    q=p.interpret("Which parameter failed?",ctx,today)
    assert q["mode"]=="summary" and q["filters"]["shift"]=="A" and q["filters"]["analysis"]=="failure"
    assert p.interpret("Export PDF",q,today)["filters"]==q["filters"]
    demo=p.demo_rows({})
    a=p.summary(demo,{"analysis":"failure"})["failure"]
    assert any(m["confirmed"] for m in a["parameters"])


def test_relative_day_pass_and_failure_trend():
    today=date(2026,12,9)
    ctx={"mode":"summary","filters":{"result":"NOT OK","presentation":"table"}}
    q=p.interpret("yesterday pass trend",ctx,today)
    assert q["mode"]=="summary" and q["filters"]=={"analysis":"pass_trend","presentation":"both","from_date":"2026-12-08","to_date":"2026-12-08"}
    rows=[{"started":"2026-12-08T08:00:00+05:30","overall_result":v} for v in ("OK","OK","NOT OK","Not tested")]
    a=p.quality_trend(rows,q["filters"])
    assert len(a["groups"])==24
    assert a["groups"][8]["ok"]==2 and a["groups"][8]["nok"]==1
    assert a["groups"][8]["pass_rate"]==pytest.approx(200/3)
    assert a["groups"][9]["pass_rate"] is None
    q=p.interpret("day before yesterday and yesterday failure trend",ctx,today)
    assert q["mode"]=="summary"
    assert q["filters"]=={"analysis":"failure","presentation":"both","from_date":"2026-12-07","to_date":"2026-12-08"}
    a=p.quality_trend(rows,q["filters"])
    assert [g["label"] for g in a["groups"]]==["2026-12-07","2026-12-08"]
    assert a["groups"][0]["failure_rate"] is None
    assert a["groups"][1]["failure_rate"]==pytest.approx(100/3)
    assert p.interpret("the day before yesterday shift B")["filters"]["shift"]=="B"
    for command,sheet in (("yesterday pass trend","Pass trend"),("day before yesterday and yesterday failure trend","Failure trend")):
        f=p.interpret(command,{"mode":"summary"})["filters"]
        records=p.demo_rows(f)
        book=load_workbook(BytesIO(e.export_excel(records,"summary",f)))
        assert len(book[sheet]._charts)==2
        assert e.export_pdf(records,"summary",f).startswith(b"%PDF")


def test_demo_feedback_consistent_with_recorded_limits():
    rows=p.demo_rows({})
    for r in rows:
        if r["overall_result"]=="Not tested":continue
        for ev in r["parameter_evidence"].values():
            assert (ev["feedback"]=="NOT OK")==ev["outside"]
        for side in ("lh","rh"):
            assert (r[side+"_result"]=="NOT OK")==any(ev["outside"] for k,ev in r["parameter_evidence"].items() if k.startswith(side+"_"))
        assert (r["overall_result"]=="NOT OK")==any(ev["outside"] for ev in r["parameter_evidence"].values())
    for serial in ("DEMO-0035","DEMO-0069"):
        r=next(r for r in rows if r["serial"]==serial)
        assert r["parameter_evidence"]["lh_press_position"]["feedback"]=="NOT OK"

def test_real_feedback_mismatch_remains_visible():
    r={"id":"x","serial":"X","started":"2026-12-08T08:00:00+05:30","ended":"2026-12-08T08:01:00+05:30","overall_result":"OK","lh_press_position":126.139,"parameter_evidence":{"lh_press_position":{"feedback":"OK","lower":124.8,"upper":126,"outside":True}}}
    a=p.failure_analysis([r],"lh_press_position")
    ev=a["events"][0]
    assert ev["feedback"]=="OK" and ev["limit_result"]=="NOT OK"
    assert ev["evidence_note"]=="Recorded OK conflicts with recorded limits"
    assert a["overall_nok"]==0


def test_every_report_help_example_parses():
    from pathlib import Path
    from html.parser import HTMLParser
    class Guide(HTMLParser):
        def __init__(self):
            super().__init__();self.commands=[]
        def handle_starttag(self,tag,attrs):
            value=dict(attrs).get("data-command")
            if tag=="button" and value:self.commands.append(value)
    guide=Guide()
    guide.feed((Path(__file__).resolve().parents[1]/"frontend/tools/reports.html").read_text(encoding="utf-8"))
    assert len(guide.commands)==28
    for command in guide.commands:
        parsed=p.interpret(command,{"mode":"summary","filters":{"from_date":"2026-12-01","to_date":"2026-12-09"}},date(2026,12,9))
        assert parsed["mode"] in ("reports","summary","spc"),command
        assert p.filters(parsed["filters"])==parsed["filters"],command


@pytest.mark.parametrize("word",["failure","failture","failtures","faliure","failuer","failue"])
def test_exact_date_range_failure_trend_spelling(word):
    command="Show reports between 05-12-2026 and 09-12-2026 "+word+" trend"
    q=p.interpret(command,{"mode":"reports","filters":{"result":"OK"}},date(2026,12,9))
    assert q["mode"]=="summary"
    assert q["filters"]=={"from_date":"2026-12-05","to_date":"2026-12-09","analysis":"failure","presentation":"both"}
    rows=[{"started":"2026-12-05T10:00:00+05:30","overall_result":v} for v in ("OK","NOT OK","Not tested")]
    a=p.quality_trend(rows,q["filters"])
    assert [g["label"] for g in a["groups"]]==["2026-12-05","2026-12-06","2026-12-07","2026-12-08","2026-12-09"]
    assert a["groups"][0]["failure_rate"]==50 and a["groups"][0]["nok"]==1
    assert a["groups"][1]["failure_rate"] is None
    assert p.interpret('Find serial "failture trend"')["filters"]["serial"]=="failture trend"


def test_exact_date_range_pass_trend():
    command="Show reports between 05-12-2026 and 09-12-2026 Pass trend"
    q=p.interpret(command,{"mode":"summary","filters":{"analysis":"failure","result":"NOT OK"}},date(2026,12,9))
    assert q["mode"]=="summary"
    assert q["filters"]=={"from_date":"2026-12-05","to_date":"2026-12-09","analysis":"pass_trend","presentation":"both"}
    rows=[{"started":"2026-12-05T10:00:00+05:30","overall_result":v} for v in ("OK","OK","NOT OK","Not tested","Incomplete","Not available")]
    a=p.quality_trend(rows,q["filters"])
    assert a["outcome"]=="ok"
    assert [g["label"] for g in a["groups"]]==["2026-12-05","2026-12-06","2026-12-07","2026-12-08","2026-12-09"]
    assert a["groups"][0]["ok"]==2 and a["groups"][0]["nok"]==1
    assert a["groups"][0]["pass_rate"]==pytest.approx(200/3)
    assert a["groups"][1]["pass_rate"] is None
    records=p.demo_rows(q["filters"])
    book=load_workbook(BytesIO(e.export_excel(records,"summary",q["filters"])))
    assert len(book["Pass trend"]._charts)==2
    assert e.export_pdf(records,"summary",q["filters"]).startswith(b"%PDF")


def test_cascading_choices_from_matching_master_data():
    # One field's current value must not hide its alternatives; other
    # selected master fields and date range must remain in force.
    from datetime import datetime,timedelta
    day=(datetime.now(p.IST).date()-timedelta(days=1)).isoformat()
    f={"from_date":day,"to_date":day}
    all_data=p.demo_rows(f,with_choices=True)
    assert len(all_data["rows"])==15
    assert all_data["choices"]["model"]==["DEMO-MODEL-1","DEMO-MODEL-2","DEMO-MODEL-3"]
    model=all_data["choices"]["model"][0]
    narrowed=p.demo_rows({**f,"model":model},with_choices=True)
    assert len(narrowed["rows"])==5
    assert narrowed["choices"]["model"]==all_data["choices"]["model"]
    assert set(narrowed["choices"]["serial"])=={r["serial"] for r in narrowed["rows"]}
    serial=narrowed["choices"]["serial"][0]
    one=p.demo_rows({**f,"model":model,"serial":serial},with_choices=True)
    assert len(one["rows"])==1 and one["choices"]["repeat_no"]==[0]
    assert one["choices"]["shift"]==[one["rows"][0]["shift"]]
    assert one["choices"]["serial"]==narrowed["choices"]["serial"]
    empty=p.demo_rows({**f,"model":model,"serial":"does-not-exist"},with_choices=True)
    assert empty["rows"]==[] and empty["choices"]["serial"]==narrowed["choices"]["serial"]

@pytest.mark.parametrize("load,position,expected",[(1,1,"OK"),(1,2,"OK"),(2,1,"NOT OK"),(2,2,"NOT OK"),(0,1,"Not tested"),(1,0,"OK"),(0,0,"Not tested"),(0,2,"Not tested"),(2,0,"NOT OK"),(1,None,"OK"),(1,3,"OK"),(None,1,"Not available"),(3,1,"Not available")])
def test_direct_side_results_ignore_position_result(load,position,expected):
    d={"general":{"started":"2026-12-08T19:00:00+00:00","ended":"2026-12-08T19:00:30+00:00"},
       "report":[{"report_sources":{"overall_result":2,"lh_result":load,"lh_position_result":position,"rh_result":1,"rh_position_result":1,
           "lh_press_position":120.0,"rh_press_position":119.9,"lh_press_load":12000,"rh_press_load":12100}}]}
    row=p.inspection(d)
    assert row["lh_result"]==expected and row["rh_result"]=="OK"
    assert row["overall_result"]=="NOT OK"
    assert row["parameter_evidence"]["lh_press_position"]["feedback"]==p.result(position)
    assert row["parameter_evidence"]["lh_press_load"]["feedback"]==p.result(load)

def test_legacy_report_raw_name_fallback():
    d={"general":{"started":"2026-12-08T19:00:00+00:00","ended":"2026-12-08T19:00:30+00:00"},
       "report":[{"report_sources":{"RP_OVERALL RESULT":1,"RP_LH PRSSING LOAD":12000,"RP_LH PRESSING RESULT":1,"RP_LH PRESSING DISTANCE RESULT":2,"RP_RH PRESSING RESULT":1,"RP_RH PRESSING DISTANCE RESULT":1}}]}
    row=p.inspection(d)
    assert row["lh_press_load"]==12000 and row["lh_result"]=="OK" and row["rh_result"]=="OK"


def test_no_position_result_required_and_no_side_inference():
    d={"general":{"started":"2026-12-08T19:00:00+00:00","ended":"2026-12-08T19:00:30+00:00"},
       "report":[{"report_sources":{"overall_result":1,"lh_result":1,"rh_result":2,"lh_press_position":120,"rh_press_position":119}}]}
    row=p.inspection(d)
    assert (row["lh_result"],row["rh_result"],row["overall_result"])==("OK","NOT OK","OK")
    d["report"][0]["report_sources"].pop("lh_result")
    d["report"][0]["report_sources"]["lh_position_result"]=1
    d["report"][0]["report_sources"]["rh_position_result"]=0
    row=p.inspection(d)
    assert (row["lh_result"],row["rh_result"],row["overall_result"])==("Not available","NOT OK","OK")
