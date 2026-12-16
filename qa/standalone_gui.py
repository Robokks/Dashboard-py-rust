"""Real browser checks against independent application servers and virtual SLMP Dashboard."""
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import socket
import threading
import time
import uvicorn
from playwright.sync_api import sync_playwright
from applications.service import create_app,ROOT
from desktop.configuration.profile import load_profile
from desktop.security.auth import Accounts
from desktop.storage import open_storage
from desktop.plc.plc_engineering import DEFAULT,save_connection
from desktop.plc.sim_plc import demo_map
from virtual_plc.server import Memory,Server

@contextmanager
def serve(app):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));sock.listen(128)
        port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(app,log_level="warning"))
        thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
        try:
            deadline=time.monotonic()+15
            while not server.started and thread.is_alive() and time.monotonic()<deadline:time.sleep(.05)
            if not server.started:raise RuntimeError("Test server not ready")
            yield f"http://127.0.0.1:{port}"
        finally:server.should_exit=True;thread.join(15)

def login(page,url):
    page.goto(url)
    page.locator("#loginName").fill("admin")
    page.locator("#loginPassword").fill("gui-test-password")
    page.locator("#loginSubmit").click()
    page.wait_for_url(lambda u:not u.endswith("/login"))

def main():
    out=Path("qa-results");out.mkdir(exist_ok=True)
    with TemporaryDirectory() as tmp,sync_playwright() as p:
        os.environ.update(DASHBOARD_DATA=tmp,DASHBOARD_PROFILE="seal-press-demo",DASHBOARD_DB_BACKEND="sqlite",DASHBOARD_BOOTSTRAP_PASSWORD="gui-test-password",DASHBOARD_AUTO_COMMANDS="0")
        profile=load_profile(ROOT);root=Path(tmp)/profile["id"];root.mkdir()
        Accounts(root)
        db=open_storage(root/"sim.sqlite","sqlite")
        test=db.register("qa","0001","P","M");db.report("result",test["id"],{"report_sources":{"lh_press_position":125.4,"rh_press_position":125.3,"lh_press_load":12450,"rh_press_load":12380,"lh_result":1,"rh_result":1,"overall_result":1}});db.end(test["id"]);db.close()
        browser=p.chromium.launch()
        for kind,selector in [("user_manager","#userList"),("report_viewer","#reportRepeat"),("data_viewer","#logList")]:
            with serve(create_app(kind)) as url:
                context=browser.new_context(viewport={"width":1280,"height":720})
                page=context.new_page();errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
                page.goto(url);page.wait_for_function("document.querySelector('#loginHeading').textContent.includes('login')")
                page.screenshot(path=str(out/(kind+"-login.png")))
                login(page,url);page.locator(selector).wait_for()
                page.wait_for_function("document.querySelector('#closeTool').textContent==='Sign out'")
                if kind=="report_viewer":
                    page.wait_for_function("document.querySelector('#overallResult').textContent==='OK'")
                    assert page.locator("#reportData tr").last.locator("td").first.inner_text()=="PLC feedback"
                    metrics=page.locator(".report-overall").evaluate("""el=>{const r=el.getBoundingClientRect(),label=el.querySelector('span'),value=el.querySelector('strong'),a=label.getBoundingClientRect(),b=value.getBoundingClientRect();return {font:parseFloat(getComputedStyle(value).fontSize),labelFont:parseFloat(getComputedStyle(label).fontSize),offset:Math.abs((b.left+b.right-r.left-r.right)/2),labelOffset:Math.abs((a.left+a.right-r.left-r.right)/2),stacked:a.bottom<=b.top,color:getComputedStyle(value).color}}""")
                    assert metrics["font"]>=30 and metrics["labelFont"]>=14 and metrics["offset"]<=2 and metrics["labelOffset"]<=2 and metrics["stacked"],metrics
                    assert metrics["color"]=="rgb(7, 91, 54)",metrics
                    for value in page.locator("#reportData td:not(:first-child)").all():
                        style=value.evaluate("""el=>{const s=getComputedStyle(el);return {font:parseFloat(s.fontSize),weight:parseInt(s.fontWeight),align:s.textAlign}}""")
                        assert style["font"]>=22 and style["weight"]>=700 and style["align"]=="center",style
                    for value in page.locator("#reportData .feedback-status").all():
                        assert value.inner_text()=="OK"
                        assert value.evaluate("el=>getComputedStyle(el).color")=="rgb(7, 91, 54)"
                        assert value.evaluate("el=>getComputedStyle(el).backgroundColor")=="rgb(220, 252, 231)"
                        assert value.evaluate("el=>el.getBoundingClientRect().width < el.parentElement.getBoundingClientRect().width")
                        assert value.evaluate("el=>getComputedStyle(el.parentElement).backgroundColor")=="rgba(0, 0, 0, 0)"
                    assert page.locator("#reportData .feedback-status").count()==2
                    assert page.locator("#reportRepeat option").first.get_attribute("title")
                    assert page.locator("#individualPanel").evaluate("el=>el.scrollWidth <= el.clientWidth+1")
                    page.locator(".report-overall").screenshot(path=str(out/"bearing-overall-result.png"))
                    assert page.locator("#reportData").inner_text().find("125.4")>=0
                    page.screenshot(path=str(out/"bearing-report.png"))
                    page.locator("#assistantHelp").click()
                    assert page.locator("#assistantHelpPanel").is_visible()
                    assert "What you should not ask" in page.locator("#assistantHelpPanel").inner_text()
                    assert page.locator("#assistantHelpPanel [data-command]").count()==28
                    page.screenshot(path=str(out/"bearing-nlp-help.png"))
                    before=page.locator("#matchCount").inner_text()
                    page.locator('[data-command="Yesterday pass trend"]').click()
                    assert page.locator("#nlpQuery").input_value()=="Yesterday pass trend"
                    assert page.locator("#assistantHelpPanel").is_hidden()
                    assert page.locator("#matchCount").inner_text()==before
                    page.locator("#nlpQuery").fill("yest")
                    assert page.locator("#nlpSuggestions").is_visible()
                    page.locator("#nlpQuery").press("ArrowDown")
                    page.locator("#nlpQuery").press("Tab")
                    assert page.locator("#nlpQuery").input_value().lower().startswith("yesterday")
                    assert page.locator("#nlpSuggestions").is_hidden()
                    page.locator("#nlpQuery").fill("yesterday B shift fail")
                    assert page.locator("#nlpSuggestions").is_visible()
                    page.locator("#nlpSuggestions [role=option]").filter(has_text="failure trend").first.click()
                    assert page.locator("#nlpQuery").input_value()=="yesterday B shift failure trend"
                    assert page.locator("#matchCount").inner_text()==before
                    page.locator("#nlpQuery").fill("today ")
                    assert page.locator("#nlpSuggestions").is_visible()
                    page.screenshot(path=str(out/"bearing-nlp-suggestions.png"))
                    page.locator("#nlpQuery").press("Escape")
                    assert page.locator("#nlpSuggestions").is_hidden()
                    page.locator("#nlpQuery").fill("Show model-wise summary for serial 0001")
                    page.locator("#nlpSend").click()
                    page.wait_for_function("document.querySelector('#summaryData').children.length>0")
                    assert page.locator("#summaryPanel").is_visible()
                    assert page.locator("#qualityGraph svg").count()==1
                    assert page.locator("#productionGraph svg").count()==1
                    assert not page.locator("#spcPanel").is_visible()
                    page.screenshot(path=str(out/"bearing-summary.png"))
                    page.locator("#spcMode").click()
                    page.wait_for_function("document.querySelector('#spcGraphs').children.length===4")
                    assert page.locator("#spcPanel").is_visible()
                    assert not page.locator("#summaryPanel").is_visible()
                    assert page.locator("#spcGraphs svg").count()==4
                    page.screenshot(path=str(out/"bearing-spc.png"))
                    page.locator("#demoToggle").click()
                    page.wait_for_function("document.querySelector('#matchCount').textContent==='315 matching tests'")
                    assert page.locator("#demoBanner").is_visible()
                    assert page.locator("#displayReport").evaluate("(e) => e.getBoundingClientRect().bottom <= innerHeight")
                    assert page.evaluate("document.documentElement.scrollHeight <= innerHeight + 1")
                    page.screenshot(path=str(out/"bearing-spc-demo.png"))
                    # All selection changes are live; no Refresh clicks.
                    page.locator("#individualMode").click()
                    page.wait_for_function("!document.querySelector('#displayReport').disabled && !document.querySelector('#individualPanel').hidden")
                    from datetime import datetime,timedelta
                    from desktop.configuration.shifts import IST
                    day=(datetime.now(IST).date()-timedelta(days=1)).isoformat()
                    page.locator("#fromDate").fill(day)
                    page.locator("#toDate").fill(day)
                    page.wait_for_function("document.querySelector('#matchCount').textContent==='15 matching tests' && !document.querySelector('#displayReport').disabled")
                    page.locator("#reportModelArrow").click()
                    page.locator("#reportModelChoices [role=option]").filter(has_text="DEMO-MODEL-1").click()
                    page.wait_for_function("document.querySelector('#matchCount').textContent==='5 matching tests' && !document.querySelector('#displayReport').disabled")
                    page.locator("#searchArrow").click()
                    serial_options=page.locator("#searchChoices [role=option]")
                    assert serial_options.count()==6
                    serial=serial_options.nth(1).inner_text()
                    page.locator("#search").fill(serial[:-1])
                    page.locator("#searchChoices [role=option]").filter(has_text=serial).wait_for(state="visible")
                    assert page.locator("#searchChoices [role=option]").filter(has_text=serial).count()==1
                    page.locator("#searchChoices [role=option]").filter(has_text=serial).click()
                    page.wait_for_function("document.querySelector('#matchCount').textContent==='1 matching tests' && !document.querySelector('#displayReport').disabled")
                    assert serial in page.locator("#generalReport").inner_text()
                    shifts=page.locator("#reportShift option").all_text_contents()
                    assert len(shifts)==2 and shifts[1] in ("A","B","C")
                    assert page.locator("#repeatNumber option").all_text_contents()==["All repeats","0"]
                    page.locator("#reportShift").select_option(shifts[1])
                    page.locator("#repeatNumber").select_option("0")
                    page.wait_for_function("document.querySelector('#matchCount').textContent==='1 matching tests' && document.querySelector('#filterStatus').textContent==='Filters update automatically.'")
                    page.screenshot(path=str(out/"bearing-cascading-selection.png"))
                    page.locator("#search").fill("UNKNOWN-SERIAL")
                    page.wait_for_function("document.querySelector('#matchCount').textContent==='0 matching tests' && !document.querySelector('#displayReport').disabled")
                    page.locator("#searchArrow").click()
                    # Own mistyped value must not hide the valid alternatives.
                    page.locator("#searchChoices [role=option]").filter(has_text=serial).wait_for(state="visible")
                    assert page.locator("#searchChoices [role=option]").filter(has_text=serial).count()==1
                    page.locator("#searchChoices [role=option]").filter(has_text=serial).click()
                    page.wait_for_function("document.querySelector('#matchCount').textContent==='1 matching tests'")
                    page.locator("#clearReport").click()
                    page.wait_for_function("document.querySelector('#matchCount').textContent==='315 matching tests' && !document.querySelector('#displayReport').disabled")
                    assert page.locator("#search").input_value()=="" and page.locator("#repeatNumber").input_value()==""
                    page.locator("#summaryMode").click()
                    page.wait_for_function("!document.querySelector('#displayReport').disabled && document.querySelector('#summaryDetailBody button')!==null")
                    assert page.locator("#drillTest,#drillSerial,#viewIndividual").count()==0
                    assert page.locator("#summaryDetailTable").is_visible()
                    # Native single-line controls need space for their full font line
                    # after padding and borders are subtracted (Windows WebView).
                    for control in ("#detailSearch","#detailClear","#detailPageSize"):
                        metrics=page.locator(control).evaluate("""el => {
                            const s=getComputedStyle(el),r=el.getBoundingClientRect();
                            return {height:r.height, content:r.height-parseFloat(s.paddingTop)-parseFloat(s.paddingBottom)-parseFloat(s.borderTopWidth)-parseFloat(s.borderBottomWidth), line:parseFloat(s.lineHeight)||parseFloat(s.fontSize)*1.2, font:parseFloat(s.fontSize)};
                        }""")
                        assert metrics["content"] >= metrics["line"], (control,metrics)
                        assert metrics["height"] >= 36 and metrics["font"] >= 13, (control,metrics)
                    page.locator("#summaryDetails").scroll_into_view_if_needed()
                    page.screenshot(path=str(out/"bearing-detailed-table-search.png"))
                    assert page.locator("#summaryDetailBody tr").count()==25
                    assert "of 315 records" in page.locator("#detailCount").inner_text()
                    page.locator("#detailNext").click()
                    assert page.locator("#detailPageLabel").inner_text().startswith("Page 2")
                    first_serial=page.locator("#summaryDetailBody tr").first.locator("td").nth(1).inner_text()
                    page.locator("#summaryDetailBody tr").first.get_by_role("button").click()
                    assert first_serial in page.locator("#generalReport").inner_text()
                    page.locator("#backToSummary").click()
                    assert page.locator("#detailPageLabel").inner_text().startswith("Page 2")
                    page.locator("#detailSearch").fill("DEMO-0015")
                    assert page.locator("#summaryDetailBody tr[data-report-id]").count()==1
                    assert "1 of 1 records" in page.locator("#detailCount").inner_text()
                    page.locator("#summaryDetailBody tr").first.get_by_role("button").click()
                    assert page.locator("#individualPanel").is_visible()
                    assert "DEMO-0015" in page.locator("#generalReport").inner_text()
                    page.locator("#backToSummary").click()
                    assert page.locator("#summaryPanel").is_visible()
                    assert "315 matching tests" in page.locator("#matchCount").inner_text()
                    assert page.locator("#detailSearch").input_value()=="DEMO-0015"
                    assert page.locator("#summaryDetailBody tr[data-report-id]").count()==1
                    page.locator("#detailSearch").fill("NO-SUCH-SERIAL")
                    assert "No matching test records" in page.locator("#summaryDetailBody").inner_text()
                    assert page.locator("#summaryDetailBody button").count()==0
                    page.locator("#detailClear").click()
                    assert page.locator("#summaryDetailBody tr[data-report-id]").count()==25
                    page.locator("#detailSearch").fill("Demo operator 1")
                    assert all("Demo operator 1" in t for t in page.locator("#summaryDetailBody tr[data-report-id]").all_text_contents())
                    page.locator("#detailClear").click()
                    page.locator("#nlpQuery").fill("Generate table shift-wise include shifts A and B exclude NOT OK")
                    page.locator("#nlpSend").click()
                    page.wait_for_function("document.querySelector('#summaryGraphs').hidden && !document.querySelector('#displayReport').disabled")
                    assert page.locator("#summaryTable").is_visible()
                    assert "include shift" in page.locator("#advancedFilters").inner_text()
                    page.screenshot(path=str(out/"bearing-nlp-table.png"))
                    page.locator("#nlpQuery").fill("Generate graph model-wise yesterday")
                    page.locator("#nlpSend").click()
                    page.wait_for_function("document.querySelector('#summaryTable').hidden && !document.querySelector('#displayReport').disabled")
                    assert page.locator("#summaryGraphs").is_visible()
                    page.screenshot(path=str(out/"bearing-nlp-graph.png"))
                    page.locator("#nlpQuery").fill("Show yesterday shift A")
                    page.locator("#nlpSend").click()
                    page.wait_for_function("document.querySelector('#nlpStatus').textContent.includes('shift: A') && !document.querySelector('#nlpSend').disabled")
                    assert page.locator("#summaryPanel").is_visible()
                    assert not page.locator("#individualPanel").is_visible()
                    page.locator("#nlpQuery").fill("today B shift summary report graph and table")
                    page.locator("#nlpSend").click()
                    page.wait_for_function("document.querySelector('#nlpStatus').textContent.includes('shift: B') && !document.querySelector('#nlpSend').disabled")
                    assert page.locator("#summaryPanel").is_visible()
                    expected=page.request.post(url+"/api/reports/query",data={"filters":{"from_date":page.locator("#fromDate").input_value(),"to_date":page.locator("#toDate").input_value(),"shift":"B"},"demo":True}).json()["rows"]
                    assert page.locator("#matchCount").inner_text()==str(len(expected))+" matching tests"
                    assert page.locator("#detailSearch").input_value()==""
                    assert page.locator("#summaryDetailBody tr[data-report-id]").count()==min(25,len(expected))
                    assert all(row.locator("td").nth(6).inner_text()=="B" for row in page.locator("#summaryDetailBody tr[data-report-id]").all())
                    page.screenshot(path=str(out/"bearing-nlp-reverse-shift.png"))
                    page.locator("#nlpQuery").fill("today all shifts")
                    page.locator("#nlpSend").click()
                    page.wait_for_function("document.querySelector('#nlpStatus').textContent.includes('matches') && !document.querySelector('#nlpSend').disabled")
                    assert page.locator("#summaryPanel").is_visible()
                    assert page.locator("#reportShift").input_value()==""
                    expected_all=page.request.post(url+"/api/reports/query",data={"filters":{"from_date":page.locator("#fromDate").input_value(),"to_date":page.locator("#toDate").input_value()},"demo":True}).json()["rows"]
                    assert page.locator("#matchCount").inner_text()==str(len(expected_all))+" matching tests"
                    assert page.locator("#summaryDetailBody tr[data-report-id]").count()==min(25,len(expected_all))
                    page.screenshot(path=str(out/"bearing-nlp-all-shifts.png"))
                    page.locator("#nlpQuery").fill("failure report with trend graph what parameter failed last 20 days")
                    page.locator("#nlpSend").click()
                    page.wait_for_function("!document.querySelector('#failurePanel').hidden && !document.querySelector('#nlpSend').disabled")
                    assert page.locator("#summaryPanel").is_visible()
                    assert not page.locator("#spcPanel").is_visible()
                    assert page.locator("#failureCounts tr").count()==4
                    assert page.locator("#failureGraphs svg").count()==5
                    assert page.locator("#failureEvents tr").count()>1
                    page.locator("#failurePanel").scroll_into_view_if_needed()
                    page.screenshot(path=str(out/"bearing-nlp-failure-analysis.png"))
                    page.locator("#clearFailure").click()
                    page.wait_for_function("document.querySelector('#failurePanel').hidden && !document.querySelector('#nlpSend').disabled")
                    page.locator("#nlpQuery").fill("yesterday pass trend")
                    page.locator("#nlpSend").click()
                    page.wait_for_function("document.querySelector('#qualityTrendTitle').textContent.startsWith('Pass trend') && !document.querySelector('#nlpSend').disabled")
                    assert page.locator("#summaryPanel").is_visible()
                    assert page.locator("#qualityTrendRows tr").count()==24
                    assert page.locator("#qualityTrendGraphs svg").count()==2
                    page.locator("#nlpQuery").fill("day before yesterday and yesterday failure trend")
                    page.locator("#nlpSend").click()
                    page.wait_for_function("document.querySelector('#qualityTrendTitle').textContent.startsWith('Failure trend') && !document.querySelector('#nlpSend').disabled")
                    assert page.locator("#summaryPanel").is_visible()
                    assert page.locator("#failurePanel").is_visible()
                    assert page.locator("#qualityTrendRows tr").count()==2
                    assert page.locator("#qualityTrendGraphs svg").count()==2
                    assert page.locator("#reportResult").input_value()==""
                    page.locator("#qualityTrendPanel").scroll_into_view_if_needed()
                    page.screenshot(path=str(out/"bearing-two-day-failure-trend.png"))
                    page.locator("#nlpQuery").fill("Show reports between 05-12-2026 and 09-12-2026 failture trend")
                    page.locator("#nlpSend").click()
                    page.wait_for_function("!document.querySelector('#nlpSend').disabled && document.querySelector('#qualityTrendRows').children.length===5")
                    assert page.locator("#summaryPanel").is_visible()
                    assert page.locator("#failurePanel").is_visible()
                    assert page.locator("#fromDate").input_value()=="2026-12-05"
                    assert page.locator("#toDate").input_value()=="2026-12-09"
                    assert page.locator("#reportResult").input_value()==""
                    assert [row.locator("td").first.inner_text() for row in page.locator("#qualityTrendRows tr").all()]==["2026-12-05","2026-12-06","2026-12-07","2026-12-08","2026-12-09"]
                    page.screenshot(path=str(out/"bearing-date-range-failure-trend.png"))
                    page.locator("#nlpQuery").fill("Show reports between 05-12-2026 and 09-12-2026 Pass trend")
                    page.locator("#nlpSend").click()
                    page.wait_for_function("!document.querySelector('#nlpSend').disabled && document.querySelector('#qualityTrendTitle').textContent.startsWith('Pass trend')")
                    assert page.locator("#summaryPanel").is_visible()
                    assert page.locator("#failurePanel").is_hidden()
                    assert page.locator("#fromDate").input_value()=="2026-12-05"
                    assert page.locator("#toDate").input_value()=="2026-12-09"
                    assert page.locator("#reportResult").input_value()==""
                    assert page.locator("#qualityTrendGraphs svg").count()==2
                    assert [row.locator("td").first.inner_text() for row in page.locator("#qualityTrendRows tr").all()]==["2026-12-05","2026-12-06","2026-12-07","2026-12-08","2026-12-09"]
                    page.screenshot(path=str(out/"bearing-date-range-pass-trend.png"))
                    previous_count=page.locator("#matchCount").inner_text()
                    page.locator("#nlpQuery").fill("Find serial x' OR 1=1 --")
                    page.locator("#nlpSend").click()
                    page.wait_for_function("document.querySelector('#nlpStatus').textContent.includes('Unable to complete request') && !document.querySelector('#nlpSend').disabled")
                    assert page.locator("#matchCount").inner_text()==previous_count
                    assert page.locator("#summaryPanel").is_visible()
                    page.locator("#nlpQuery").fill("View individual report serial DEMO-0015")
                    page.locator("#nlpSend").click()
                    page.wait_for_function("!document.querySelector('#individualPanel').hidden && !document.querySelector('#nlpSend').disabled")
                    assert "DEMO-0015" in page.locator("#generalReport").inner_text()
                    for report_mode in ("reports","summary","spc"):
                        for fmt in ("xlsx","pdf"):
                            selected={"serial":"DEMO-0015"} if report_mode=="reports" else {}
                            export=page.request.post(url+"/api/reports/bulk/"+fmt,data={"filters":selected,"mode":report_mode,"demo":True})
                            assert export.ok,export.text() if not export.ok else ""
                            content=export.body()
                            assert content.startswith(b"%PDF" if fmt=="pdf" else b"PK")
                            (out/("DEMO_SML_"+report_mode+"."+fmt)).write_bytes(content)
                page.screenshot(path=str(out/(kind+".png")))
                page.locator("#closeTool").click();page.wait_for_url("**/login")
                assert not errors,errors
                context.close()
        mapping=demo_map(profile);plc=Server(0,Memory(mapping));worker=threading.Thread(target=plc.serve_forever,daemon=True);worker.start()
        cfg=deepcopy(DEFAULT);cfg.update(engine="virtual_slmp");cfg["slmp"]={"ip":"127.0.0.1","port":plc.server_address[1]}
        save_connection(root/"plc-connection.json",cfg)
        try:
            from desktop.app import app
            with serve(app) as url:
                context=browser.new_context(viewport={"width":1100,"height":750})
                page=context.new_page();errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
                page.goto(url)
                page.wait_for_function("document.getElementById('loginRig')?.textContent === 'Bearing Press Test Rig'")
                assert page.title()=="Bearing Press Test Rig — Login"
                login(page,url)
                page.wait_for_function("document.getElementById('health')?.textContent === '● PLC Online'")
                assert page.locator(".header-connection .sim-label").count()==0
                # Exercise actual DI-driven SVG motion with deterministic I/O responses.
                # Same-named DO signals deliberately oppose DI feedback.
                fixture={"up":True,"down":False,"quality":"good","connected":True,"present":True}
                def fixture_feedback(route):
                    def row(name,value):
                        return {"name":name,"value":value,"quality":fixture["quality"]}
                    route.fulfill(json={"connected":fixture["connected"],"groups":{
                        "DI":[row("FIXTURE CYL.-1 UP",fixture["up"]),row("FIXTURE CYL.-1 DOWN",fixture["down"]),row("TEST UNIT PRESENCE",fixture["present"])],
                        "DO":[row("FIXTURE CYL.-1 UP",not fixture["up"]),row("FIXTURE CYL.-1 DOWN",not fixture["down"])]}})
                page.route("**/api/io",fixture_feedback)
                def expect_fixture(state,position):
                    page.wait_for_function("""([state,position]) => {
                        const lift=document.getElementById('pressFixtureLift');
                        return lift.dataset.state===state && lift.dataset.confirmedPosition===position;
                    }""",arg=[state,position])
                expect_fixture("up","up")
                assert page.locator("#pressFixtureLift").get_attribute("transform")=="translate(0 -28)"
                assert page.locator("#pressWorkpiece").is_visible()
                assert page.locator("#fixtureFeedback").is_hidden()
                alignment=page.evaluate("""() => {
                    const svg=document.getElementById('pressMimic');
                    const center=(id) => {
                        const e=document.getElementById(id),b=e.getBBox();
                        return new DOMPoint(b.x+b.width/2,b.y+b.height/2)
                            .matrixTransform(e.getCTM()).matrixTransform(svg.getCTM().inverse());
                    };
                    const left=center('fixtureLeftPort'),right=center('fixtureRightPort');
                    const lh=center('lhRod'),rh=center('rhRod');
                    const piece=center('pressWorkpiece');
                    const bottom=document.getElementById('pressWorkpiece').getBBox();
                    const saddle=document.getElementById('fixtureSaddle').getBBox();
                    return {left:left.y,right:right.y,lh:lh.y,rh:rh.y,
                            midpoint:(left.x+right.x)/2,piece:piece.x,
                            seat:bottom.y+bottom.height-saddle.y,
                            label:!![...svg.querySelectorAll('text')].find(e=>e.textContent.includes('FIXTURE CYLINDER')||e.textContent.includes('UP CONFIRMED'))};
                }""")
                assert all(abs(alignment[k]-120)<0.01 for k in ("left","right","lh","rh")),alignment
                assert abs(alignment["midpoint"]-380)<0.01 and abs(alignment["piece"]-380)<0.01,alignment
                assert abs(alignment["seat"])<0.01 and not alignment["label"],alignment
                page.screenshot(path=str(out/"fixture-up.png"))
                fixture.update(up=False,down=False)
                expect_fixture("unconfirmed","up")
                fixture.update(up=True,down=True)
                expect_fixture("conflict","up")
                assert page.locator("#pressFixtureLift").get_attribute("opacity")==".65"
                fixture.update(up=False,down=True)
                expect_fixture("down","down")
                assert page.locator("#pressFixtureLift").get_attribute("transform")=="translate(0 0)"
                assert page.locator("#pressFixtureLift").get_attribute("opacity")=="1"
                page.screenshot(path=str(out/"fixture-down.png"))
                fixture.update(connected=False,up=True,down=False)
                expect_fixture("stale","down")
                assert page.locator("#pressWorkpiece").is_hidden()
                fixture.update(connected=True,present=False)
                expect_fixture("up","up")
                assert page.locator("#pressWorkpiece").is_hidden()
                page.unroute("**/api/io",fixture_feedback)
                # Verify the actual dashboard's enlarged status lamps and responsive layout.
                for width,height,theme in ((1649,928,"light"),(1366,768,"dark")):
                    page.set_viewport_size({"width":width,"height":height})
                    page.locator("#overviewIO .overview-io-state").first.wait_for()
                    page.locator("#pressIO .overview-io-state").first.wait_for()
                    page.evaluate("(theme) => document.body.classList.toggle('light', theme === 'light')",theme)
                    result=page.evaluate("""() => {
                        const card=document.querySelector('#overviewIO .overview-io-state');
                        const table=document.querySelector('#pressIO .overview-io-state');
                        const visibleStates=[...document.querySelectorAll('#pressIO .overview-io-state')];
                        return {
                            cardFont:parseFloat(getComputedStyle(card).fontSize),
                            cardLamp:parseFloat(getComputedStyle(card,'::before').width),
                            cardHeight:card.getBoundingClientRect().height,
                            tableFont:parseFloat(getComputedStyle(table).fontSize),
                            tableLamp:parseFloat(getComputedStyle(table,'::before').width),
                            fits:visibleStates.every(e=>e.getBoundingClientRect().width<=e.closest('td').clientWidth)
                        };
                    }""")
                    assert result["cardFont"]>=17 and result["cardLamp"]>=16 and result["cardHeight"]>=34,result
                    assert result["tableFont"]>=15 and result["tableLamp"]>=13 and result["fits"],result
                    page.screenshot(path=str(out/("dashboard-io-"+str(width)+"-"+theme+".png")))
                page.set_viewport_size({"width":1100,"height":750})
                page.goto(url+"/tools/diag")
                page.locator('[data-view="telegramData"]').click()
                page.locator("#telegramFormat").select_option("raw")
                page.wait_for_function("document.querySelector('#telegramQuality').textContent==='GOOD' && document.querySelectorAll('#telegram tr').length===200")
                assert page.locator("#telegram tr").first.inner_text().split()[1]=="D1600"
                page.screenshot(path=str(out/"telegram-data.png"))
                page.locator("#telegramGroup").select_option("Fault")
                page.wait_for_function("document.querySelectorAll('#telegram tr').length===50")
                page.locator("#filter").fill("D1500")
                page.wait_for_function("document.querySelectorAll('#telegram tr').length===1")
                page.goto(url+"/tools/tags");page.locator("#plcCommunication").click()
                page.locator("#plcEngine").select_option("real_slmp")
                page.locator("#slmp_ip").fill("192.168.5.1")
                page.locator("#slmp_port").fill("5000")
                page.locator("#saveConnectionDraft").click()
                page.wait_for_function("document.querySelector('#connectionError').textContent.includes('Settings saved offline')")
                assert page.locator("#applyConnection").is_enabled()
                page.screenshot(path=str(out/"plc-connection-draft.png"))
                page.locator("#cancelConnection").click()
                page.locator("#plcCommunication").click()
                assert page.locator("#slmp_ip").input_value()=="192.168.5.1"
                page.locator("#cancelConnection").click()
                # Simulate a stale backend response with the new frontend.
                def old_backend(route):
                    response=route.fetch()
                    payload=response.json()
                    for key in ("draft","map_saved","connection_api_revision"):payload.pop(key,None)
                    route.fulfill(response=response,json=payload)
                page.route("**/api/plc/connection",old_backend)
                page.locator("#plcCommunication").click()
                page.wait_for_function("document.querySelector('#connectionError').textContent.includes('Backend version')")
                assert page.locator("#saveConnectionDraft").is_disabled()
                assert page.locator("#applyConnection").is_disabled()
                page.locator("#cancelConnection").click()
                page.unroute("**/api/plc/connection")
                page.locator("#mappingMode").select_option("slmp")
                page.once("dialog",lambda dialog:dialog.accept())
                page.locator("#demoTags").click()
                page.wait_for_function("document.querySelector('#error').textContent.includes('demo tags loaded')")
                page.locator("#saveTags").click()
                page.wait_for_function("document.querySelector('#error').textContent.includes('Configuration saved')")
                page.screenshot(path=str(out/"virtual-demo-tag-map.png"))
                page.locator("#mappingMode").select_option("hardware")
                page.locator("#demoTags").wait_for(state="hidden")
                page.wait_for_function("document.querySelectorAll('#tagRows tr').length===0")
                page.goto(url+"/tools/diag")
                page.locator("#rawTCPButton").click()
                page.locator("#rawStart").click()
                page.wait_for_function("document.querySelector('#rawFrames').textContent.includes('TX')")
                page.locator("#rawFrames tr").filter(has_text="RX").first.click()
                page.wait_for_function("document.querySelector('#rawHex').textContent.startsWith('D0 00')")
                page.screenshot(path=str(out/"raw-tcp-monitor.png"))
                page.locator("#rawStop").click()
                page.goto(url+"/tools/profile");page.locator("#addProfile").click()
                page.locator("#newProfileName").fill("GUI-TEST");page.locator("#nameForm button[type=submit]").click()
                page.get_by_label("Parameter 1 name",exact=True).fill("Press force")
                page.get_by_label("Parameter 1 value",exact=True).fill("20")
                page.get_by_label("Parameter 2 name",exact=True).fill("Holding time")
                page.get_by_label("Parameter 2 value",exact=True).fill("30")
                page.locator("#saveProfiles").click()
                page.wait_for_function("document.querySelector('#error').textContent.includes('Profiles saved')")
                page.screenshot(path=str(out/"profile-array-controls.png"))
                page.goto(url+"/tools/shifts")
                page.get_by_label("Shift name 1",exact=True).fill("Morning")
                page.locator("#saveShifts").click()
                page.wait_for_function("document.querySelector('#error').textContent.includes('Configuration saved')")
                page.reload()
                page.wait_for_function("document.querySelector('[aria-label=\\\"Shift name 1\\\"]')?.value==='Morning'")
                page.screenshot(path=str(out/"shift-configuration.png"))
                page.locator("#operatorTab").click()
                page.locator("#addOperator").click()
                page.get_by_label("Operator ID",exact=True).fill("OP-001")
                page.get_by_label("Operator name",exact=True).fill("Demo operator 1")
                page.locator("#saveShifts").click()
                page.wait_for_function("document.querySelector('#error').textContent.includes('Operator list saved')")
                page.reload();page.locator("#operatorTab").click()
                page.wait_for_function("document.querySelector('#operatorRows input')?.value==='OP-001'")
                page.screenshot(path=str(out/"operator-configuration.png"))
                created=page.request.post(url+"/api/users",data={"name":"production-user","password":"test-password","role":"Operator","permissions":["view","simulate","reports","logs"]})
                assert created.status==200,created.text()
                op_context=browser.new_context(viewport={"width":1280,"height":720})
                op_page=op_context.new_page();op_page.goto(url)
                op_page.locator("#loginName").fill("production-user")
                op_page.locator("#loginPassword").fill("test-password")
                op_page.locator("#loginSubmit").click()
                op_page.wait_for_url("**/operator-selection")
                assert op_page.locator("#operatorSelection").is_visible()
                assert op_page.locator("#confirmOperator").is_disabled()
                op_page.locator("#operatorChoice").select_option("OP-001")
                op_page.screenshot(path=str(out/"operator-selection.png"))
                op_page.locator("#confirmOperator").click()
                op_page.wait_for_function("document.querySelector('#operatorName')?.textContent.includes('OP-001')")
                assert "Demo operator 1" in op_page.locator("#operatorName").inner_text()
                assert not op_page.locator("#operatorSelection").count()
                op_context.close()
                # Original administrator account does not need operator selection.
                page.goto(url+"/tools/database");page.locator("#backend").wait_for()
                page.locator("#testConnection").click()
                page.wait_for_function("document.querySelector('#error').textContent.includes('Connection test passed')")
                page.screenshot(path=str(out/"database-configuration.png"))
                assert not errors,errors
                context.close()
        finally:plc.shutdown();plc.server_close();worker.join(5)
        browser.close()
if __name__=="__main__":main()
