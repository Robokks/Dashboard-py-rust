"""Browser-based functional QA using the real Rust simulator and local application routes."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import urllib.request
from playwright.sync_api import sync_playwright


def assert_background_blink(page):
    page.emulate_media(reduced_motion="no-preference")
    for selector in ("#popupMessage .attention", "#instruction .instruction-body.attention"):
        states = page.locator(selector).first.evaluate("""element => {
            const animation = element.getAnimations()[0];
            if (!animation) throw Error('Missing background animation');
            const duration = animation.effect.getComputedTiming().duration;
            animation.pause();
            const sample = time => {
                animation.currentTime = time;
                return {background: getComputedStyle(element).backgroundColor,
                        opacity: getComputedStyle(element).opacity,
                        textOpacity: getComputedStyle(element.querySelector('span')).opacity};
            };
            const result = [sample(0), sample(duration * .75)];
            animation.play();
            return result;
        }""")
        assert states[0]["background"] != states[1]["background"], states
        assert all(s["opacity"] == "1" and s["textOpacity"] == "1" for s in states), states


def assert_popup_size(page, width, height):
    actual = page.locator("#instruction").evaluate("""el => {
        const r = el.getBoundingClientRect();
        return {width:r.width,height:r.height,screenWidth:innerWidth,screenHeight:innerHeight,
                left:r.left,top:r.top,right:r.right,bottom:r.bottom};
    }""")
    assert abs(actual["width"] - min(width, actual["screenWidth"] - 48)) <= 1, actual
    assert abs(actual["height"] - min(height, actual["screenHeight"] - 56)) <= 1, actual
    assert actual["left"] >= 0 and actual["top"] >= 0, actual
    assert actual["right"] <= actual["screenWidth"] + 1 and actual["bottom"] <= actual["screenHeight"] + 1, actual


def main():
    output = Path("qa-results")
    output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        env = {**os.environ, "DASHBOARD_DATA": temp,
               "DASHBOARD_BOOTSTRAP_PASSWORD": "gui-test-password",
               "DASHBOARD_AUTO_COMMANDS": "0"}
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "desktop.app:app",
                                   "--host", "127.0.0.1", "--port", "18765"], env=env)
        try:
            for _ in range(150):
                try:
                    urllib.request.urlopen("http://127.0.0.1:18765/", timeout=1).close()
                    break
                except OSError:
                    if server.poll() is not None:
                        raise RuntimeError("Backend exited")
                    time.sleep(.2)
            else:
                raise RuntimeError("Backend not ready")

            with sync_playwright() as p:
                browser = p.chromium.launch()
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                errors = []
                context.on("page", lambda new_page: new_page.on("pageerror", lambda error: errors.append(str(error))))
                context.tracing.start(screenshots=True, snapshots=True, sources=True)
                try:
                    page = context.new_page()
                    page.goto("http://127.0.0.1:18765/")
                    assert page.url.endswith("/login")
                    page.wait_for_function("document.body.classList.contains('light')")
                    assert page.locator("[role=tab]").count() == 0
                    # Current approved login layout caps the form at 540 CSS pixels.
                    shell = page.locator(".login-shell").bounding_box()
                    assert 0 < shell["width"] <= 541 and shell["x"] >= 0
                    assert shell["x"] + shell["width"] <= 1441
                    assert shell["y"] >= 0 and shell["y"] + shell["height"] <= 901
                    assert page.locator(".login-side").count() == 0
                    assert not page.locator(".login-help").evaluate("el => el.open")
                    page.wait_for_function("document.getElementById('loginRig').textContent === 'Bearing Press Test Rig'")
                    assert page.title() == "Bearing Press Test Rig — Login"
                    page.screenshot(path=str(output / "01-login.png"))
                    page.locator("#loginPassword").fill("incorrect-password")
                    page.locator("#loginSubmit").click()
                    page.locator("#loginError").wait_for(state="visible")
                    assert page.url.endswith("/login")
                    page.locator("#showPassword").click()
                    assert page.locator("#loginPassword").get_attribute("type") == "text"
                    page.locator("#showPassword").click()
                    assert page.locator("#loginPassword").get_attribute("type") == "password"
                    page.locator("#loginPassword").fill("gui-test-password")
                    page.locator("#loginSubmit").click()
                    page.wait_for_url("http://127.0.0.1:18765/")
                    page.wait_for_function("document.getElementById('health')?.textContent.includes('PLC Online')")
                    assert page.locator("#operatorScreen option").count() == 3
                    assert page.locator("[role=tab]").count() == 0
                    assert page.locator("#resultParameters").is_hidden()
                    assert page.locator("#rigTitle").inner_text() == "Bearing Press Test Rig"
                    assert page.locator("#pressMimic").is_visible()
                    # Shaft ends must be on the workpiece axis in both fixture positions.
                    geometry=page.locator("#pressMimic").evaluate("""svg => {
                        const center=id=>{const e=svg.querySelector('#'+id);return Number(e.getAttribute('y'))+Number(e.getAttribute('height'))/2};
                        return {body:center('workpieceBody'),left:center('fixtureLeftPort'),right:center('fixtureRightPort'),ram:center('lhRod')};
                    }""")
                    assert geometry["body"]==geometry["left"]==geometry["right"]
                    assert geometry["left"]==geometry["ram"]  # fixture DOWN is the alignment position
                    assert geometry["left"]-28<geometry["ram"]  # fixture UP lifts the shaft above the press axis
                    assert not page.locator("#legacyMimic").is_visible()
                    assert page.locator("#metrics .card").count() == 5
                    assert page.locator("body").evaluate("(el)=>el.classList.contains('light')")
                    assert page.locator(".sim").count() == 0

                    def assert_compact_toolbar():
                        result = page.locator(".tool-strip").evaluate("""nav => {
                            const buttons = [...nav.querySelectorAll('button:not([hidden])')];
                            const rects = buttons.map(b => b.getBoundingClientRect());
                            return {count: buttons.length, tools: buttons.map(b => b.dataset.tool), height: nav.getBoundingClientRect().height,
                                    sameRow: rects.every(r => Math.abs(r.top - rects[0].top) < 1),
                                    fits: nav.scrollWidth <= nav.clientWidth + 1,
                                    maxIcon: Math.max(...buttons.map(b => b.querySelector('svg').getBoundingClientRect().width))};
                        }""")
                        expected_tools = ["settings", "shifts", "barcode", "profiles", "profile", "models",
                                          "popups", "download", "fault", "tags", "diag", "io",
                                          "reports", "logs", "users", "sim", "sequence_ids", "backup"]
                        assert result["count"] == len(expected_tools), result
                        assert result["tools"] == expected_tools, result
                        assert result["sameRow"] and result["fits"], result
                        assert result["height"] <= 50 and result["maxIcon"] == 24, result

                    assert_compact_toolbar()
                    page.screenshot(path=str(output / "02-main-idle.png"))

                    def open_tool(name):
                        selected = page.locator("#operatorScreen").input_value()
                        with page.expect_popup() as pop:
                            page.locator(f'[data-tool="{name}"]').click()
                        child = pop.value
                        child.wait_for_load_state()
                        assert child.url.endswith("/tools/" + name)
                        child.locator("#closeTool").wait_for()
                        child.wait_for_function("document.body.classList.contains('light')")
                        assert page.locator("#operatorScreen").input_value() == selected
                        expected_tabs = {"logs": ["graphTab", "tableTab"],
                                         "fault": ["fhHistory", "fhAnalysis"]}.get(name, [])
                        assert child.locator("[role=tab]").evaluate_all("tabs => tabs.map(t => t.id)") == expected_tabs
                        return child

                    for name in ("download", "settings", "barcode", "profiles", "models", "popups", "tags", "diag", "io", "reports", "logs", "users", "fault", "sequence_ids", "backup"):
                        child = open_tool(name)
                        child.wait_for_timeout(350)
                        if name == "models":
                            child.locator("#addModel").click()
                            child.locator("#models input").nth(0).fill("QA Model")
                            child.locator("#models input").nth(1).fill("11")
                            key=child.locator("#models [aria-label=\"Serial master key 1\"]")
                            if key.evaluate("(el)=>el.tagName")=="SELECT":key.select_option(index=1)
                            else:key.fill("QA")
                            child.locator(".program-label").nth(0).fill("Test 1")
                            child.locator(".program-value").nth(0).fill("1")
                            child.locator("#addProgram").click()
                            child.locator(".program-label").nth(1).fill("Test 2")
                            child.locator(".program-value").nth(1).fill("2")
                            child.locator("#saveCatalog").click()
                            child.wait_for_function("document.getElementById(\'catalogStatus\').textContent.includes(\'Catalog saved\')")
                            child.locator("#modelSelect").select_option("QA Model")
                            child.locator("#programSelect").select_option("Test 2")
                            child.locator("#applySelection").click()
                            child.wait_for_function("document.getElementById(\'savedSelection\').textContent.includes(\'Test 2\')")
                            child.screenshot(path=str(output / "model-selection.png"))
                        if name == "sequence_ids":
                            from io import BytesIO
                            from openpyxl import Workbook
                            book=Workbook()
                            book.active.title="Sequence"
                            book.active.append(("ID","Description"))
                            book.active.append((2,"QA sequence"))
                            ws=book.create_sheet("Interlock")
                            ws.append(("ID","Description"));ws.append((101,"QA interlock"))
                            stream=BytesIO();book.save(stream);book.close()
                            child.wait_for_function("document.getElementById('seqCount').textContent.includes('IDs')")
                            child.locator("#idFile").set_input_files({"name":"IDs.xlsx","mimeType":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet","buffer":stream.getvalue()})
                            child.wait_for_function("document.getElementById('saveIds').disabled === false")
                            assert "QA sequence" in child.locator("#seqRows").inner_text()
                            assert "QA interlock" in child.locator("#ilRows").inner_text()
                            child.locator("#discardIds").click()
                            assert "QA sequence" not in child.locator("#seqRows").inner_text()
                            child.screenshot(path=str(output / "sequence-ids.png"))
                        if name == "backup":
                            assert child.locator("#openDeployment").is_visible()
                            child.screenshot(path=str(output / "backup-manager-entry.png"))
                        if name == "settings":
                            child.locator("#configFields .settings-card").first.wait_for()
                            child.locator("#autoOutputs").click()
                            child.locator("#autoDialog").wait_for(state="visible")
                            child.locator("#retentionDays").fill("365")
                            child.locator("#autoSave").click()
                            child.wait_for_function("document.getElementById('autoStatus').textContent.includes('Saved')")
                            child.screenshot(path=str(output / "automatic-outputs.png"))
                            child.locator("#autoClose").click()
                            assert child.locator("#configFields .settings-card").count() == 2
                            assert child.locator("#barcodeFields, #settingsJson, #backup").count() == 0
                        if name == "barcode":
                            child.locator("#barcodeFields .settings-card").first.wait_for()
                            assert child.locator("#configFields, #settingsJson").count() == 0
                            assert child.locator("#mappingFields").count() == 0
                        if name == "profiles":
                            assert child.locator("#configFields, #barcodeFields, #settingsJson, textarea").count() == 0
                            child.locator("#addMapping").click()
                            child.locator("#mappingMatch").fill("QA-MAP")
                            child.locator("#mappingProfile").select_option("DEMO")
                            child.screenshot(path=str(output / "profile-add-mapping.png"))
                            child.locator("#applyMapping").click()
                            child.locator("#mappingEditor").wait_for(state="hidden")
                            child.locator("#addMapping").click()
                            child.locator("#mappingMatch").fill("QA-MAP")
                            child.locator("#mappingProfile").select_option("DEMO")
                            child.locator("#applyMapping").click()
                            assert "already" in child.locator("#mappingEditorError").inner_text()
                            child.locator("#cancelMapping").click()
                            child.locator("#editMapping").click()
                            child.locator("#mappingMatch").fill("QA-MAP-EDIT")
                            child.locator("#applyMapping").click()
                            child.locator("#mappingSearch").fill("NO-MATCH")
                            assert child.locator("#mappingFields tr").count() == 0
                            child.locator("#clearMappingFilters").click()
                            child.get_by_role("radio",name="Select QA-MAP-EDIT",exact=True).check()
                            child.locator("#deleteMapping").click()
                            child.locator("#cancelMappingConfirm").click()
                            assert child.locator("#mappingFields .mapping-key").first.inner_text() == "QA-MAP-EDIT"
                            child.locator("#saveSettings").click()
                            child.wait_for_function("document.getElementById('error').dataset.state === 'ok'")
                            child.locator("#reloadMapping").click()
                            child.wait_for_function("document.getElementById('addMapping').disabled === false")
                            assert child.locator("#mappingFields .mapping-key").first.inner_text() == "QA-MAP-EDIT"
                            child.get_by_role("radio",name="Select QA-MAP-EDIT",exact=True).check()
                            child.locator("#deleteMapping").click()
                            child.locator("#confirmMappingAction").click()
                            child.locator("#saveSettings").click()
                            child.wait_for_function("document.getElementById('error').dataset.state === 'ok'")
                            assert child.locator("#mappingFields tr").count() == 0
                        if name == "popups":
                            child.locator("#popupList option").first.wait_for(state="attached")
                            assert child.locator("#definitionTitle").inner_text() == "Component inspection"
                            assert child.locator("#importFile").is_disabled()
                            child.locator("#popupSearch").fill("no-such-popup")
                            assert child.locator("#popupList option").count() == 0
                            child.locator("#popupSearch").fill("105")
                            assert child.locator("#popupList option").count() == 1
                            child.locator('[data-definition-view="parameters"]').click()
                            assert child.locator('[data-group="parameters"]').is_visible()
                            assert not child.locator('[data-group="buttons"]').is_visible()
                            child.locator('[data-definition-view="all"]').click()
                            child.locator("#openImport").click()
                            child.locator("#formatHelp").click()
                            child.locator("#formatDialog").wait_for(state="visible")
                            child.locator("#closeFormat").click()
                            child.locator("#masterFile").set_input_files({"name":"Popup_Master.csv","mimeType":"text/csv","buffer":b"Record type,Popup ID\\n"})
                            child.locator("#importFile").click()
                            child.locator("#importConfirm").wait_for(state="visible")
                            child.locator("#cancelImport").click()
                            child.locator("#closeImport").click()
                            child.locator("#editPopup").click()
                            child.locator("#edit-title").fill("Inspection updated")
                            child.locator("#edit-width_px").fill("720")
                            child.locator("#edit-height_px").fill("480")
                            child.locator("#applyDefinition").click()
                            child.locator("#savePopups").click()
                            child.wait_for_function("document.getElementById('importStatus').dataset.state === 'ok'")
                            assert child.locator("#definitionTitle").inner_text() == "Inspection updated"
                            child.locator("#editPopup").click()
                            child.locator("#edit-title").fill("Component inspection")
                            child.locator("#applyDefinition").click()
                            child.locator("#savePopups").click()
                            child.wait_for_function("document.getElementById('importStatus').dataset.state === 'ok'")
                            assert child.locator("#definitionTitle").inner_text() == "Component inspection"
                            child.locator("#duplicatePopup").click()
                            assert child.locator("#edit-id").input_value() != "105"
                            assert child.locator("#edit-value").input_value() != "105"
                            assert not child.locator("#edit-enabled").is_checked()
                            child.locator("#edit-title").fill("QA copy")
                            assert child.locator("#edit-width_px").input_value() == "720"
                            assert child.locator("#edit-height_px").input_value() == "480"
                            child.locator("#applyDefinition").click()
                            child.locator("#previewPopup").click()
                            child.locator("#instruction").wait_for(state="visible")
                            assert child.locator("#popupTitle").inner_text() == "QA copy"
                            assert_popup_size(child, 720, 480)
                            old_viewport = child.viewport_size
                            child.set_viewport_size({"width":600,"height":420})
                            assert_popup_size(child, 720, 480)
                            child.locator("#closePreview").wait_for(state="visible")
                            child.set_viewport_size(old_viewport)
                            # Both background phases must differ without hiding text.
                            assert_background_blink(child)
                            assert child.locator("#popupValues > div").count() == 2
                            child.locator("#popupButtons button").first.click()
                            assert "No PLC write" in child.locator("#popupStatus").inner_text()
                            child.locator("#closePreview").click()
                            child.locator('[data-definition-view="content"]').click()
                            child.locator('[data-group="content"]').get_by_role("button",name="Edit",exact=True).first.click()
                            child.locator("#edit-type").select_option("image")
                            assert child.locator("#browseMedia").is_visible()
                            # Browser tests exercise the UI; Qt native_smoke exercises the real picker.
                            child.locator("#edit-path").fill("Images/QA.png")
                            assert child.locator("#edit-path").input_value() == "Images/QA.png"
                            child.locator("#cancelEdit").click()
                            # Persist a new popup with a modified instruction, not only an existing title.
                            child.locator('[data-group="content"]').get_by_role("button",name="Edit",exact=True).first.click()
                            child.locator("#edit-text").fill("QA saved blinking instruction")
                            child.locator("#edit-text_align").select_option("center")
                            child.locator("#edit-vertical_align").select_option("bottom")
                            child.locator("#edit-blink").check()
                            child.locator("#edit-blink_ms").fill("750")
                            child.locator("#edit-background").fill("#ffffff")
                            child.locator("#edit-blink_background").fill("#ffe3a3")
                            child.locator("#applyDefinition").click()
                            child.locator("#savePopups").click()
                            child.wait_for_function("document.getElementById('importStatus').dataset.state === 'ok'")
                            child.reload()
                            child.locator("#popupList option").nth(1).wait_for(state="attached")
                            child.locator("#popupList").select_option("106")
                            child.locator("#previewPopup").click()
                            child.locator("#instruction").wait_for(state="visible")
                            assert "QA saved blinking instruction" in child.locator("#popupMessage").inner_text()
                            alignment = child.locator("#popupMessage .instruction-text").first.evaluate("""el => {
                                const style = getComputedStyle(el), box = el.getBoundingClientRect(),
                                      text = el.querySelector('span').getBoundingClientRect();
                                return {horizontal:style.textAlign, vertical:style.justifyContent,
                                        spare:box.height-text.height,
                                        bottomGap:box.bottom-text.bottom};
                            }""")
                            assert alignment["horizontal"] == "center" and alignment["vertical"] in ("flex-end", "end", "flow-end"), alignment
                            assert alignment["spare"] > 0 and alignment["bottomGap"] <= 20, alignment
                            assert_popup_size(child, 720, 480)
                            assert child.locator("#popupMessage .attention").first.evaluate("el => el.style.getPropertyValue('--blink-highlight')") == "#ffe3a3"
                            assert_background_blink(child)
                            child.locator("#closePreview").click()
                            child.locator("#deletePopup").click()
                            child.locator("#confirmAction").click()
                            child.locator("#savePopups").click()
                            child.wait_for_function("document.getElementById('importStatus').dataset.state === 'ok'")
                            child.locator('[data-definition-view="all"]').click()
                            assert child.locator("#popupList option").count() == 1
                            for width,height in ((960,640),(800,500)):
                                child.set_viewport_size({"width":width,"height":height})
                                assert child.evaluate("""() => {
                                    const h=document.querySelector('.popup-command-bar').getBoundingClientRect(),
                                          f=document.querySelector('.popup-footer').getBoundingClientRect(),
                                          b=document.getElementById('openImport').getBoundingClientRect();
                                    return h.top>=0 && h.bottom<=innerHeight && f.bottom<=innerHeight+1 &&
                                           b.bottom<=f.top && document.documentElement.scrollWidth<=innerWidth+1 && document.documentElement.scrollHeight<=innerHeight+1;
                                }""")
                                child.screenshot(path=str(output / f"popup-config-{width}x{height}.png"))
                            child.set_viewport_size({"width":960,"height":640})
                        if name == "tags":
                            child.locator('[data-group="Calibration"]').wait_for()
                            child.locator("#addTag").click()
                            child.locator('#tagRows input[aria-label="name"]').fill("M_SENSITIVITY")
                            child.locator('#tagRows input[aria-label="address"]').fill("SIM.M_SENSITIVITY")
                            child.locator('#tagRows input[aria-label="Array count"]').fill("48")
                            child.locator("#saveTags").click()
                            child.wait_for_function("document.getElementById('error').textContent === 'Configuration saved'")
                            child.reload()
                            child.locator('#tagRows input[aria-label="name"]').wait_for()
                            assert child.locator('#tagRows input[aria-label="Array count"]').input_value() == "48"
                            child.screenshot(path=str(output / "tags-calibration.png"), full_page=True)
                            child.locator("#mappingMode").select_option("slmp")
                            child.locator('[data-group="TripLimits"]').wait_for()
                            child.locator('[data-group="Telegram"]').click()
                            assert child.locator("#arrayAddress").input_value() == "D1600[200]"
                            assert child.locator("#arrayLength").input_value() == "200"
                            assert child.locator("#tagAddressHeading").inner_text() == "Local word index"
                            assert child.locator('#tagRows input[aria-label="Local word index"]').first.input_value() == "0"
                            child.screenshot(path=str(output / "tags-slmp-telegram.png"), full_page=True)
                            address_field=child.locator("#arrayAddress")
                            address_field.fill("D1600[199]")
                            child.locator("#closeTool").click()
                            child.locator("#discardDialog").wait_for(state="visible")
                            child.screenshot(path=str(output / "unsaved-changes-dialog.png"))
                            child.locator('#discardDialog button[value="cancel"]').click()
                            assert address_field.input_value() == "D1600[199]"
                            address_field.fill("D1600[200]")
                            child.locator('[data-group="Fault"]').click()
                            assert child.locator("#arrayAddress").input_value() == "D1500[50]"
                            assert child.locator('#tagRows input[aria-label="Array count"]').input_value() == "50"
                        if name == "io":
                            child.wait_for_function("document.getElementById('ioHealth').dataset.state === 'ok'")
                            assert child.locator("#ioHealth").inner_text().endswith(" CONNECTED")
                            assert child.locator(".io-panel").count() == 4
                            assert child.locator("#rowsDI .io-indicator").count() >= 2
                            assert "No mapped channels" in child.locator("#rowsAO").inner_text()
                            child.locator("#ioConfigure").click()
                            child.locator("#ioConfig").wait_for(state="visible")
                            child.locator("#addIO").click()
                            child.locator('#ioEditRows input[aria-label="name"]').last.fill("QA analog output")
                            child.locator('#ioEditRows select[aria-label="group"]').last.select_option("AO")
                            child.locator('#ioEditRows input[aria-label="address"]').last.fill("D3000")
                            child.locator("#saveIO").click()
                            child.locator("#ioConfig").wait_for(state="hidden")
                            child.wait_for_function("document.getElementById('rowsAO').textContent.includes('UNAVAILABLE')")
                            child.screenshot(path=str(output / "io-diagnostics.png"), full_page=True)
                        if name == "diag":
                            child.locator(".engine-card").first.wait_for()
                            assert child.locator(".engine-card").count() == 4
                            assert child.locator(".resource-meter").count() == 3
                            assert child.locator("#timingChart").is_visible()
                            child.locator('[data-view="barcodeScanner"]').click()
                            child.locator("#scannerHealth").wait_for(state="visible")
                            assert child.locator("#barcodeScanner img").get_attribute("src")=="/assets/barcode-sample.svg"
                            child.wait_for_function("document.getElementById('scannerHealth').textContent.includes('COM PORT NOT CONFIGURED')")
                            assert child.locator("#scannerResult").inner_text()=="TEST NOT READY"
                            assert child.locator("#scannerNewTest").is_disabled()
                            child.locator("#modelVerifySerial").fill("QA123")
                            child.locator("#modelVerifyRun").click()
                            child.wait_for_function("!['CHECKING','WAITING FOR VERIFICATION'].includes(document.getElementById('modelVerifyStatus').textContent)")
                            assert child.locator("#modelVerifyFields").count()==1
                            assert child.locator("#modelVerifyHistory").count()==1
                            child.screenshot(path=str(output / "diagnostics-barcode.png"))
                            child.locator('[data-view="communication"]').click()
                            assert child.locator("#groupQuality").is_visible()
                            assert child.locator("#comm").is_visible()
                            child.locator('[data-view="telegramData"]').click()
                            child.locator("#filter").wait_for(state="visible")
                            child.wait_for_function("document.getElementById('telegram').textContent.toLowerCase().includes('heartbeat')")
                            child.locator("#filter").fill("heartbeat")
                            child.wait_for_function("document.getElementById('telegram').textContent.toLowerCase().includes('heartbeat')")
                            assert child.locator("#telegram tr").count() >= 1
                            child.locator("#telegramFormat").select_option("raw")
                            child.locator("#filter").fill("D1600")
                            child.wait_for_function("document.getElementById('telegram').textContent.includes('D1600')")
                            child.screenshot(path=str(output / "diagnostics-telegram.png"))
                            child.locator("#telegramFormat").select_option("decoded")
                            child.locator("#filter").fill("")
                            child.locator('[data-view="trace"]').click()
                            assert child.locator("#events").is_visible()
                            child.locator('[data-view="overview"]').click()
                            child.locator("#pauseDiag").click()
                            assert child.locator("#pauseDiag").get_attribute("aria-pressed") == "true"
                            child.locator("#pauseDiag").click()
                        if name == "download":
                            child.locator("#downloadRecipe").wait_for()
                            assert child.locator("#downloadLog").is_visible()
                            assert child.locator("#dlProfileStatus").inner_text() == "Not sent"
                            child.locator("#configureSources").click()
                            child.locator("#sourceDialog").wait_for(state="visible")
                            child.locator("#source_setup_trip").fill("D:/QA/system-setup.dtlg")
                            assert child.locator("#separateSetupSources").is_hidden()
                            assert "Separate files are not required" in child.locator("#combinedSetupHint").inner_text()
                            assert child.locator("#previewDtlg").is_enabled()
                            child.locator("#source_setup_trip").fill("")
                            assert child.locator("#separateSetupSources").is_visible()
                            assert not child.locator("#separateSetupSources").evaluate("el=>el.open")
                            child.locator("#cancelSources").click()
                        if name == "users":
                            child.locator("#addUser").click()
                            child.locator("#userEditor").wait_for(state="visible")
                            child.locator("#userName").fill("qa-operator")
                            child.locator("#userPassword").fill("qa-operator-password")
                            child.locator("#confirmPassword").fill("qa-operator-password")
                            child.screenshot(path=str(output / "user-add.png"))
                            child.locator("#saveUser").click()
                            child.locator("#userEditor").wait_for(state="hidden")
                            child.locator('[data-name="qa-operator"]').click()
                            child.locator("#editUser").click()
                            child.locator("#userRole").select_option("Supervisor")
                            child.screenshot(path=str(output / "user-edit.png"))
                            child.locator("#saveUser").click()
                            child.locator("#userEditor").wait_for(state="hidden")
                            child.locator('[data-name="qa-operator"]').click()
                            assert "Supervisor" in child.locator('[data-name="qa-operator"]').inner_text()
                            child.locator("#deleteUser").click()
                            child.locator("#deleteUserDialog").wait_for(state="visible")
                            child.screenshot(path=str(output / "user-delete.png"))
                            child.locator("#confirmDelete").click()
                            child.locator('[data-name="qa-operator"]').wait_for(state="detached")
                            child.locator("#auditView").click()
                            child.locator("#audit").get_by_text("user deleted",exact=True).wait_for()
                            child.locator("#accountView").click()
                        if name == "fault":
                            child.locator("#faultConfig").click()
                            child.locator("#catalogAdmin").wait_for(state="visible")
                            child.locator("#faultFile").set_input_files({"name":"faults.csv","mimeType":"text/csv","buffer":b"Fault ID,Fault Name,Cause,Remedy\n205,GUI Fault,Simulated cause,Simulated remedy\n"})
                            child.locator("#importFaultCatalog").click()
                            child.wait_for_function("document.getElementById('error').textContent === 'Fault catalog imported'")
                        if name == "fault":
                            child.locator("#cancelFaultConfig").click()
                            assert child.locator(".fv-description").count() == 2
                            child.locator("#faultHistory").click()
                            child.locator("#faultHistoryDialog").wait_for(state="visible")
                            child.wait_for_function("document.getElementById('fhPage').textContent.length > 0")
                            assert child.locator("#fhHistoryPanel").is_visible()
                            assert not child.locator("#fhAnalysisPanel").is_visible()
                            child.screenshot(path=str(output / "fault-history.png"))
                            child.locator("#fhAnalysis").click()
                            child.locator("#fhMetrics .fh-metric").first.wait_for(state="visible")
                            assert not child.locator("#fhHistoryPanel").is_visible()
                            child.screenshot(path=str(output / "fault-analysis.png"))
                            child.locator("#fhClose").click()
                        child.screenshot(path=str(output / (name + ".png")), full_page=True)
                        child.close()

                    sim = open_tool("sim")
                    sim.wait_for_function("document.getElementById('commandMode')?.textContent.includes('Manual')")
                    sim.screenshot(path=str(output / "simulator-lab.png"))

                    def click_action(selector):
                        with sim.expect_response(lambda response: "/api/sim" in response.url and response.request.method == "POST") as result:
                            sim.locator(selector).click()
                        assert result.value.ok, result.value.text()

                    click_action('[data-act="start"]')
                    click_action('[data-act="request"][data-command="1"]')
                    page.locator("#barcode").wait_for(state="visible")
                    page.screenshot(path=str(output / "03-barcode.png"))
                    page.locator("#part").fill("P")
                    page.locator("#serial").fill("GUI-001")
                    page.locator("#model").fill("M")
                    page.locator("#submit").click()
                    page.locator("#barcode").wait_for(state="hidden")
                    click_action('[data-act="request"][data-command="2"]')
                    click_action('[data-act="timestamp"]')
                    page.wait_for_function("document.getElementById('details').textContent.includes('GUI-001')")
                    page.wait_for_function("document.getElementById('lhHead').getAttribute('transform') !== 'translate(0 0)'")
                    page.wait_for_function("document.getElementById('pressFeedbackStatus').textContent === 'LIVE POSITION FEEDBACK'")
                    page.wait_for_function("""() => {
                        const lh=document.getElementById('lhHead').getAttribute('transform');
                        const rh=document.getElementById('rhHead').getAttribute('transform');
                        return lh && rh && Math.abs(parseFloat(lh.slice(10))) !== Math.abs(parseFloat(rh.slice(10)));
                    }""")
                    page.screenshot(path=str(output / "04-main-running.png"))
                    for screen in ("trend", "digital"):
                        page.locator("#operatorScreen").select_option(screen)
                        page.locator("#" + screen).wait_for(state="visible")
                        page.wait_for_timeout(400)
                        page.screenshot(path=str(output / (screen + ".png")))
                    assert page.locator("#digitalgrid .card").count() == 25
                    # Check geometry, not merely the presence of 25 elements.
                    for width, height in ((1920,1080),(1440,900),(1366,768),(1280,720),(1024,600)):
                        page.set_viewport_size({"width":width,"height":height})
                        for theme in ("light","dark"):
                            if page.locator("body").evaluate("el => el.classList.contains('light')") != (theme == "light"):
                                page.locator("#theme").click()
                            page.wait_for_function("""() => {
                                const main=document.querySelector('.operator-main'), grid=document.getElementById('digitalgrid'),
                                      health=document.getElementById('digitalHealth'), tiles=[...grid.children];
                                const m=main.getBoundingClientRect(), g=grid.getBoundingClientRect(), h=health.getBoundingClientRect(),
                                      padding=parseFloat(getComputedStyle(main).paddingBottom);
                                const first=tiles[0].getBoundingClientRect();
                                return tiles.length===25 && Math.abs(m.bottom-padding-h.bottom)<=3 &&
                                  main.scrollHeight<=main.clientHeight+2 && main.scrollWidth<=main.clientWidth+2 &&
                                  g.bottom<=h.top && tiles.every(tile=>{
                                    const t=tile.getBoundingClientRect(),v=tile.querySelector('.digital-value').getBoundingClientRect();
                                    return t.top>=g.top-1 && t.bottom<=g.bottom+1 && t.left>=g.left-1 && t.right<=g.right+1 &&
                                      Math.abs(t.height-first.height)<=2 && Math.abs(t.width-first.width)<=2 && v.height>=12;
                                  });
                            }""")
                            page.screenshot(path=str(output / f"digital-fit-{width}x{height}-{theme}.png"))
                    if not page.locator("body").evaluate("el => el.classList.contains('light')"):
                        page.locator("#theme").click()
                    page.set_viewport_size({"width":1440,"height":900})
                    page.locator("#digitalConfigure").click()
                    page.locator("#displayConfig").wait_for(state="visible")
                    assert page.locator("#displayEditRows tr").count() == 25
                    page.locator("#addDisplayPage").click()
                    page.locator("#editPageName").fill("Drive readings")
                    page.locator('#displayEditRows select[aria-label="tag"]').first.select_option("speed")
                    page.locator('#displayEditRows input[aria-label="alias"]').first.fill("Input speed")
                    page.screenshot(path=str(output / "digital-parameter-config.png"))
                    page.locator("#saveDisplayConfig").click()
                    page.locator("#displayConfig").wait_for(state="hidden")
                    page.locator("#digitalPage").select_option("1")
                    assert page.locator(".digital-name").first.inner_text() == "Input speed"
                    page.locator("#operatorScreen").select_option("trend")
                    page.locator("#trendConfigure").click()
                    page.locator("#displayConfig").wait_for(state="visible")
                    page.locator("#addTrendPlot").click()
                    page.locator('#displayEditRows input[aria-label="alias"]').last.fill("Additional plot")
                    page.screenshot(path=str(output / "trend-parameter-config.png"))
                    page.locator("#saveDisplayConfig").click()
                    page.locator("#displayConfig").wait_for(state="hidden")
                    assert "Additional plot" in page.locator("#trendLegend").inner_text()
                    page.locator("#operatorScreen").select_option("main")
                    click_action("#popupTest")
                    page.locator("#instruction").wait_for(state="visible")
                    assert_background_blink(page)
                    assert_popup_size(page, 720, 480)
                    page.screenshot(path=str(output / "instruction.png"))
                    click_action("#popupClear")
                    page.locator("#instruction").wait_for(state="hidden")
                    assert page.locator("#instruction .instruction-body.attention").count() == 0
                    click_action('[data-act="request"][data-command="6"]')
                    click_action('[data-act="datalog"]')
                    click_action("#inject")
                    page.locator("#fault").wait_for(state="visible")
                    assert "GUI Fault" in page.locator("#faults").inner_text()
                    assert "Simulated remedy" in page.locator("#faults").inner_text()
                    assert page.locator(".fv-description").count() == 2
                    assert page.locator("#ack").is_enabled()
                    for width,height in ((1920,1080),(1366,768),(1024,600)):
                        page.set_viewport_size({"width":width,"height":height})
                        assert page.locator("#fault").evaluate("""d => {
                            const r=d.getBoundingClientRect(), f=d.querySelector('.fv-footer').getBoundingClientRect(),
                                  l=d.querySelector('.fault-select').getBoundingClientRect(),
                                  t=d.querySelector('.fault-detail').getBoundingClientRect();
                            return r.top>=0 && r.bottom<=innerHeight+1 && r.left>=0 && r.right<=innerWidth+1 &&
                                   l.bottom<=t.top+1 && f.bottom<=r.bottom+1 &&
                                   [...d.querySelectorAll('footer button:not([hidden])')].every(b=>b.getBoundingClientRect().bottom<=innerHeight);
                        }""")
                        page.screenshot(path=str(output / f"fault-active-{width}x{height}.png"))
                    page.set_viewport_size({"width":1440,"height":900})
                    page.screenshot(path=str(output / "fault-active.png"))
                    page.locator("#exit").click()
                    page.locator("#fault").wait_for(state="hidden")
                    with page.expect_response(lambda response: response.url.endswith("/api/sim")
                                              and response.request.post_data_json == {"action": "fault_ack"}) as reset:
                        page.locator("#faultReset").click()
                    assert reset.value.ok
                    page.wait_for_function("document.getElementById('faultResetStatus').textContent.includes('pulse sent')")
                    assert page.locator("#status").inner_text() == "FAULT STATUS"
                    click_action("#clear")
                    page.wait_for_function("document.getElementById('faultReset').disabled")
                    click_action('[data-act="stop"]')
                    sim.close()

                    report = open_tool("reports")
                    report.locator("#reportRepeat option").first.wait_for(state="attached")
                    report.locator("#displayReport").click()
                    report.wait_for_function("document.getElementById('generalReport').textContent.includes('GUI-001')")
                    report.screenshot(path=str(output / "report-populated.png"), full_page=True)
                    report.close()

                    for width,height in ((1024,600),(1280,720),(1366,768)):
                        page.set_viewport_size({"width":width,"height":height})
                        for screen in ("main","digital","trend"):
                            page.locator("#operatorScreen").select_option(screen)
                            assert page.locator(".operator-main").evaluate("el => el.clientWidth >= el.scrollWidth - 1")
                            assert page.locator("#closeApp").is_visible()
                            if screen == "main":
                                page.wait_for_function("""() => {
                                    const main = document.querySelector('.operator-main');
                                    const details = document.getElementById('details').getBoundingClientRect();
                                    const bounds = main.getBoundingClientRect();
                                    const tables = [...document.querySelectorAll('#pressIO table')];
                                    const cards = [...document.querySelectorAll('#metrics .card')];
                                    return main.scrollHeight <= main.clientHeight + 1 &&
                                        details.bottom <= bounds.bottom + 1 &&
                                        tables.length === 5 && cards.length === 5 &&
                                        tables.every((table, i) => {
                                            const t = table.getBoundingClientRect(), c = cards[i].getBoundingClientRect();
                                            return Math.abs(t.left - c.left) <= 1 && Math.abs(t.width - c.width) <= 1;
                                        });
                                }""")
                        page.locator("#operatorScreen").select_option("main")
                        page.screenshot(path=str(output / f"responsive-{width}x{height}.png"))
                    page.set_viewport_size({"width": 1280, "height": 720})
                    assert_compact_toolbar()
                    page.screenshot(path=str(output / "light-1280.png"), full_page=True)
                    page.locator("#theme").click()
                    assert not page.locator("body").evaluate("(el)=>el.classList.contains('light')")
                    page.screenshot(path=str(output / "dark-1280.png"), full_page=True)
                    page.locator("#theme").click()
                    assert page.locator("body").evaluate("(el)=>el.classList.contains('light')")
                    page.screenshot(path=str(output / "light-1280.png"), full_page=True)
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    page.locator("#logout").click()
                    page.wait_for_url("**/login")
                    assert not errors, errors
                except Exception:
                    for index, current_page in enumerate(context.pages):
                        try:
                            current_page.screenshot(path=str(output / f"gui-failure-{index}.png"), timeout=5000)
                        except Exception as capture_error:
                            print("Failure screenshot unavailable:", capture_error)
                    raise
                finally:
                    context.tracing.stop(path=str(output / "gui-trace.zip"))
                    browser.close()
        finally:
            server.terminate()
            try:
                server.wait(timeout=15)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    main()
