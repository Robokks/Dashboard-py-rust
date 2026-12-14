"""Exercise the actual PySide6 desktop shell against the compiled Rust simulator."""
import json
import multiprocessing
import os
import socket
import tempfile
import threading
import time
import traceback
from datetime import date
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import uvicorn

os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication, QLabel
from desktop.launch import DesktopWindow, TOOL_WINDOW_SIZES
from desktop.log_recovery import write_manifest
from desktop.logging_engine import CHANNELS, write_samples
from desktop.splash import StartupSplash
from desktop.profile import load_profile


def pump_gui(milliseconds):
    # Do not monopolize the Python interpreter while Qt dispatches events.
    deadline = time.monotonic() + milliseconds / 1000
    while time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(.01)


def serve_backend(listener, stop, ready):
    # Independent process: real FastAPI, Rust IPC and PLC freshness policy.
    from desktop.app import app
    server = uvicorn.Server(uvicorn.Config(app, timeout_graceful_shutdown=5))
    def monitor():
        while not server.started and not stop.is_set():
            time.sleep(.05)
        if server.started:
            ready.set()
        stop.wait()
        server.should_exit = True
    threading.Thread(target=monitor, daemon=True).start()
    server.run(sockets=[listener])


def wait_until(predicate, message, timeout=25):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        pump_gui(100)
    raise RuntimeError(message)


def evaluate(view, script):
    result = []
    view.page().runJavaScript(script, lambda value: result.append(value))
    wait_until(lambda: bool(result), "JavaScript callback did not return")
    return result[0]


def qa_request(view, path, payload=None, method=None):
    options = {"method": method or ("GET" if payload is None else "POST")}
    if payload is not None:
        options.update(headers={"Content-Type": "application/json"}, body=json.dumps(payload))
    evaluate(view, """window.qaResponse = null;
        fetch(%s, %s).then(async r => {
            window.qaResponse = JSON.stringify({status:r.status, body:await r.json()});
        }).catch(e => {window.qaResponse = JSON.stringify({error:String(e)});});
        true""" % (json.dumps(path), json.dumps(options)))
    wait_until(lambda: evaluate(view, "window.qaResponse !== null"), f"{path} response timed out")
    response = json.loads(evaluate(view, "window.qaResponse"))
    assert response.get("status") == 200, response
    return response["body"]


def screenshot(view, path):
    view.raise_()
    view.activateWindow()
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        pump_gui(200)
        pixmap = view.grab()
        image = pixmap.toImage()
        colors = {image.pixel(x, y) for x in range(0, image.width(), 30)
                  for y in range(0, image.height(), 30)}
        if image.width() >= 500 and image.height() >= 300 and len(colors) >= 5:
            if not pixmap.save(str(path)):
                raise RuntimeError(f"Could not save native screenshot: {path.name}")
            return
    raise RuntimeError(f"Native screenshot appears blank or too small: {path.name}")


def open_tool(view, tool):
    evaluate(view, f"document.querySelector('[data-tool={tool}]').click();true")
    wait_until(lambda: len(view.children_windows) == 1,
               f"Qt did not open the {tool} window")
    child = view.children_windows[0]
    assert child.isWindow()
    assert evaluate(view, "document.getElementById('operatorScreen').value") == "main"
    return child


def close_tool(view, child):
    evaluate(child, "document.getElementById('closeTool').click();true")
    wait_until(lambda: not view.children_windows, "Native tool window did not close")


def fits_viewport(view, *ids):
    return evaluate(view, """%s.every(id => {
        const rect = document.getElementById(id).getBoundingClientRect();
        return rect.width > 0 && rect.height > 0 && rect.left >= 0 &&
               rect.top >= 0 && rect.right <= innerWidth + 1 && rect.bottom <= innerHeight + 1;
    })""" % json.dumps(ids))


def main_fit(view):
    return json.loads(evaluate(view, """(() => {
        const main = document.querySelector('.operator-main');
        const status = main.querySelector('.machine-status').getBoundingClientRect();
        const details = main.querySelector('#details').getBoundingClientRect();
        return JSON.stringify({
            statusGap: details.top - status.bottom,
            roomBelow: main.getBoundingClientRect().bottom - details.bottom,
            verticalOverflow: main.scrollHeight - main.clientHeight,
            horizontalOverflow: main.scrollWidth - main.clientWidth,
            viewport: [innerWidth, innerHeight],
            panels: Object.fromEntries(['.overview-split','.process-panel','#pressMimic','#pressIO','#metrics','.machine-status','#details'].map(selector => {
                const r = document.querySelector(selector).getBoundingClientRect();
                return [selector, {top:r.top, height:r.height, bottom:r.bottom}];
            })),
        });
    })()"""))


def assert_main_fit(fit, label):
    assert (fit["statusGap"] >= 0 and 0 <= fit["roomBelow"] <= 18 and
            fit["verticalOverflow"] <= 1 and fit["horizontalOverflow"] <= 1), (
        f"Status or test details do not fit at {label}: {fit}"
    )

def check_overview_io_bindings(view, output):
    # Use the active simulator digital map rather than obsolete legacy I/O
    # diagnostic mappings, which are intentionally overridden by active tags.
    def digital(group, name, value):
        qa_request(view, "/api/sim/digital", {"group": group, "name": name, "value": value}, "PUT")

    def geometry_state(expected):
        return evaluate(view, """(() => {
            const state = document.getElementById('pressPresence').dataset.state;
            const hidden = getComputedStyle(document.getElementById('pressWorkpiece')).display === 'none';
            return state === %s && hidden === (state !== 'on');
        })()""" % json.dumps(expected))

    qa_request(view, "/api/sim/digital", {"reset": True}, "PUT")
    wait_until(lambda: geometry_state("unavailable"), "Unset mapped presence must not appear as an empty-confirmed fixture")
    digital("DO", "FIXTURE CYL.-1 UP", False)
    digital("DI", "FIXTURE CYL.-1 UP", True)
    digital("DO", "MACHINE HOME INDICATION", True)
    digital("DI", "TEST UNIT PRESENCE", False)
    wait_until(lambda: geometry_state("off"), "Fixture must be empty with valid false DI feedback")
    wait_until(lambda: evaluate(view, """(() => {
        const indicator = group => [...document.querySelectorAll('#pressIO [data-group="' + group + '"]')]
            .find(item => item.dataset.channel === 'FIXTURE CYL.-1 UP');
        const home = document.querySelector('#pressIO [data-channel="MACHINE HOME INDICATION"]');
        return indicator('DO').dataset.state === 'off' && indicator('DI').dataset.state === 'on' &&
            home.dataset.state === 'on';
    })()"""), "The same-named DO and DI must display their own cached values")
    screenshot(view, output / "native-main-fixture-empty.png")
    digital("DI", "TEST UNIT PRESENCE", True)
    wait_until(lambda: geometry_state("on"), "Workpiece must appear with valid true DI feedback")
    screenshot(view, output / "native-main-fixture-present.png")

    def connection(enabled):
        qa_request(view, "/api/sim", {"action": "connect", "enabled": enabled})

    connection(False)
    wait_until(lambda: geometry_state("stale"), "Stale presence must hide the workpiece and mark feedback stale")
    connection(True)
    wait_until(lambda: geometry_state("on"), "Workpiece should return after feedback reconnects")
    qa_request(view, "/api/sim/digital", {"reset": True}, "PUT")


def check_main_controls(view):
    assert evaluate(view, """(() => {
        const screen = document.getElementById('operatorScreen');
        const status = document.getElementById('status').getBoundingClientRect();
        const interlock = document.getElementById('interlock').getBoundingClientRect();
        const reset = document.getElementById('faultReset').getBoundingClientRect();
        const feedback = [...document.querySelectorAll('#pressIO table')];
        const readouts = [...document.querySelectorAll('#metrics .card')];
        const aligned = feedback.length === 5 && feedback.every((table, index) => {
            const upper = table.getBoundingClientRect();
            const lower = readouts[index].getBoundingClientRect();
            return Math.abs(upper.left - lower.left) <= 1 && Math.abs(upper.width - lower.width) <= 1;
        });
        return aligned && document.getElementById('resultParameters').hidden &&
            reset.top <= status.top && reset.bottom >= interlock.bottom &&
            reset.left >= Math.max(status.right, interlock.right) &&
            Math.abs(status.right - interlock.right) <= 1 &&
            !document.querySelector('.workspace-bar [role=tab]') &&
            interlock.top >= status.bottom && interlock.width >= status.width &&
            ['trend', 'digital', 'main'].every(id => {
                screen.value = id;
                screen.dispatchEvent(new Event('change'));
                return !document.getElementById(id).classList.contains('hidden') &&
                    document.querySelectorAll('.operator-main > section:not(.hidden)').length === 1;
            });
    })()""")

    def simulate(action, **fields):
        return qa_request(view, "/api/sim", {"action": action, **fields})

    simulate("interlock", id=7)
    wait_until(lambda: evaluate(view, """document.getElementById('interlock').dataset.state === 'active'
               && document.getElementById('interlock').textContent.startsWith('ID 7')"""),
               "Interlock strip must show the active ID")
    simulate("interlock", id=0)
    wait_until(lambda: evaluate(view, "document.getElementById('interlock').dataset.state === 'clear'"),
               "The interlock strip must clear when the ID is zero")
    fault = simulate("fault", index=0, id=205)
    try:
        assert fault["telegram"]["faults"][0] == 205 and fault["telegram"]["bench_status"] == 2, fault["telegram"]
        wait_until(lambda: evaluate(view, """document.getElementById('fault').open &&
                   document.getElementById('status').textContent === 'FAULT STATUS' &&
                   !document.getElementById('faultReset').disabled"""), "Fresh fault status and reset permission did not arrive")
        evaluate(view, "document.getElementById('exit').click();document.getElementById('faultReset').click();true")
        wait_until(lambda: evaluate(view, "document.getElementById('faultResetStatus').textContent.includes('pulse sent')"),
                   "Fault Reset pulse was not confirmed")
        # Check authoritative PLC feedback independently of transient rendering.
        state = qa_request(view, "/api/state")
        assert state["telegram"]["faults"][0] == 205, "Reset request must not clear the active fault"
        assert state["telegram"]["bench_status"] == 2, "Reset request must not change the faulted machine state"
        wait_until(lambda: evaluate(view, """document.getElementById('health').classList.contains('online') &&
                   document.getElementById('status').textContent === 'FAULT STATUS' &&
                   document.getElementById('faultArrayStatus').dataset.state === 'active'"""),
                   "Fault must remain visible after reset and fresh telemetry")
    finally:
        # Only the test's injected simulator fault is cleared here.
        cleared = simulate("clear_fault", index=0)
        assert cleared["telegram"]["faults"][0] == -1
    wait_until(lambda: evaluate(view, """document.getElementById('health').classList.contains('online') &&
               document.getElementById('status').textContent === 'MACHINE IDLE' &&
               document.getElementById('faultReset').disabled"""),
               "Fault Reset must disable after confirmed fault clearance")


def maximize(view, label):
    view.showMaximized()
    screen = view.screen()
    desktop, available = screen.geometry(), screen.availableGeometry()
    wait_until(lambda: view.isMaximized() and view.width() >= available.width() - 20 and
               evaluate(view, f"Math.abs(innerWidth - {view.width()}) <= 1 && "
                              f"Math.abs(innerHeight - {view.height()}) <= 1"),
               f"{label} did not settle in the maximized Windows work area")
    viewport = evaluate(view, "innerWidth + 'x' + innerHeight + ' DPR ' + devicePixelRatio")
    frame = view.frameGeometry()
    print(f"{label}: display {desktop.width()}x{desktop.height()}, "
          f"work area {available.width()}x{available.height()}, screen DPR {screen.devicePixelRatio()}, "
          f"frame {frame.width()}x{frame.height()}, Qt view {view.width()}x{view.height()}, "
          f"web view {viewport}", flush=True)


def check_maximized_login(view, output):
    maximize(view, "Maximized login")
    wait_until(lambda: evaluate(view, """document.getElementById('loginClientLogo')?.naturalWidth > 0 &&
                                         document.querySelector('.login-company img')?.naturalWidth > 0 &&
                                         Boolean(document.getElementById('loginClock')?.textContent.trim())"""),
               "Login client logo or clock did not load")
    layout = json.loads(evaluate(view, """(() => {
        const logo = document.getElementById('loginClientLogo').getBoundingClientRect();
        const rig = document.getElementById('loginRig').getBoundingClientRect();
        const form = document.querySelector('.login-shell').getBoundingClientRect();
        const company = document.querySelector('.login-company').getBoundingClientRect();
        const clock = document.getElementById('loginClock');
        const clockRect = clock.getBoundingClientRect();
        const fits = rect => rect.width > 0 && rect.height > 0 &&
            rect.left >= 0 && rect.top >= 0 &&
            rect.right <= innerWidth + 1 && rect.bottom <= innerHeight + 1;
        return JSON.stringify({
            logoFits: fits(logo) && logo.width >= 200 && Math.abs(logo.left - rig.left) < 2 &&
                logo.top < innerHeight * .2,
            signInLayout: fits(rig) && fits(form) && rig.right < form.left &&
                Math.abs((rig.top + rig.bottom - form.top - form.bottom) / 2) <= 2 &&
                Math.abs((form.top + form.bottom - innerHeight) / 2) <= innerHeight * .1,
            companyFits: fits(company) && Math.abs(company.left - rig.left) < 2 &&
                company.bottom > innerHeight * .8,
            clockFits: fits(clockRect) && Math.abs(clockRect.right - form.right) < 2 &&
                clockRect.bottom > innerHeight * .8,
            largeClock: Math.max(...[clock, ...clock.querySelectorAll('*')]
                .map(element => parseFloat(getComputedStyle(element).fontSize))) >= 28,
            footerRemoved: !document.querySelector('.login-footer'),
            correctBrand: document.querySelector('.login-company img').src.endsWith('/dynaspede-login.png'),
            approvedLayout: getComputedStyle(document.querySelector('.login-layout')).backgroundImage.includes('linear-gradient') &&
                !document.body.innerText.includes('INDUSTRIAL TEST SYSTEM') &&
                !document.body.innerText.includes('Machine control and data acquisition'),
            viewportFits: document.documentElement.scrollWidth <= innerWidth + 1 &&
                document.documentElement.scrollHeight <= innerHeight + 1,
        });
    })()"""))
    assert all(layout.values()), f"Maximized login elements are misplaced: {layout}"
    clock_before = evaluate(view, "document.getElementById('loginClock').textContent")
    wait_until(lambda: evaluate(view, "document.getElementById('loginClock').textContent") != clock_before,
               "Login clock did not update", timeout=3)
    screenshot(view, output / "native-login-maximized.png")
    view.showNormal()

    view.resize(1024, 600)
    wait_until(lambda: evaluate(view, "innerWidth === 1024 && innerHeight === 600"),
               "Login did not settle at 1024 × 600")
    assert fits_viewport(view, "loginClientLogo", "loginRig", "loginForm", "loginClock")
    assert evaluate(view, "document.getElementById('loginClientLogo').getBoundingClientRect().width >= 200")
    assert evaluate(view, "document.documentElement.scrollHeight <= innerHeight + 1 && "
                         "document.documentElement.scrollWidth <= innerWidth + 1")


def check_settings(view, output):
    child = open_tool(view, "settings")
    wait_until(lambda: evaluate(child, "document.getElementById('saveSettings')?.disabled === false"),
               "Settings did not initialize")
    assert evaluate(child, "document.querySelectorAll('#configFields .settings-card').length === 2 && !document.getElementById('barcodeFields') && !document.getElementById('settingsJson')")
    assert fits_viewport(child, "closeTool", "saveSettings")
    screenshot(child, output / "native-settings.png")
    evaluate(child, "document.querySelector('#configFields input[type=number]').value = '125';document.getElementById('saveSettings').click();true")
    wait_until(lambda: evaluate(child, "document.getElementById('error').dataset.state === 'ok'"), "Logging settings did not save")
    assert qa_request(child, "/api/settings")["regular"]["interval_ms"] == 125
    close_tool(view, child)
    for tool, selector in (("barcode", "#barcodeFields"), ("profiles", "#mappingFields")):
        child = open_tool(view, tool)
        ready_id = "addMapping" if tool == "profiles" else "saveSettings"
        wait_until(lambda: evaluate(child, f"document.getElementById('{ready_id}')?.disabled === false"), "Configuration did not initialize")
        assert evaluate(child, f"!!document.querySelector('{selector}') && !document.getElementById('configFields')")
        assert evaluate(child, "!!document.getElementById('mappingFields')") == (tool == "profiles")
        assert evaluate(child, "!document.getElementById('settingsJson')")
        assert fits_viewport(child, "closeTool", "saveSettings")
        screenshot(child, output / ("native-" + tool + ".png"))
        close_tool(view, child)


def seed_recording(root):
    today = date.today()
    ident = uuid4().hex
    folder = root / "regular" / str(today.year) / today.isoformat() / ident
    folder.mkdir(parents=True)
    samples = {
        "speed": (0, 1, 2, 3),
        "torque": (5, 2, 8, 6),
        "pressure": (1, 8, 2, 10),
        "temperature": (30, 31, 36, 34),
        "power": (0, .07, .16, .12),
        "step": (0, 1, 1, 2),
        "bench_status": (1, 1, 1, 1),
        "pc_command": (0, 1, 0, 6),
    }
    rows = [(1_700_000_000.0 + index, *(samples[channel][index] for channel in CHANNELS))
            for index in range(4)]
    write_samples(folder / "QA-001.tdms", rows)
    write_manifest(folder / "manifest.json",
                   {"id": ident, "kind": "regular", "serial": "QA-001", "repeat": 0,
                    "files": ["QA-001.tdms"]})
    return ident


def check_tdms(view, output, data_root):
    child = open_tool(view, "logs")
    wait_until(lambda: evaluate(child, "document.getElementById('logStatus')?.textContent === 'No recordings found.'"),
               "The TDMS viewer did not load")
    assert evaluate(child, """(() => {
        const selection = document.getElementById('logSelection').getBoundingClientRect();
        const workspace = document.getElementById('logWorkspace').getBoundingClientRect();
        return selection.right <= workspace.left && selection.width > 0;
    })()"""), "Recorded test selection must be on the left"
    assert evaluate(child, """document.getElementById('showLog').disabled &&
                              document.getElementById('graphEmpty').getBoundingClientRect().height > 0""")
    assert fits_viewport(child, "logExcel", "logText", "closeTool")
    screenshot(child, output / "native-tdms-empty.png")
    ident = seed_recording(data_root)
    evaluate(child, "document.getElementById('refreshLogs').click();true")
    wait_until(lambda: evaluate(child, f"document.getElementById('logList').value === '{ident}' && "
                                     "!document.getElementById('showLog').disabled"),
               "The TDMS recording or its channels did not load")
    assert evaluate(child, "['logExcel', 'logText'].every(id => !document.getElementById(id).disabled)")
    evaluate(child, """(() => {
        const select = document.getElementById('logChannels');
        const channels = new Set(['timestamp', 'speed', 'torque', 'pressure', 'temperature']);
        for (const option of select.options) option.selected = channels.has(option.value);
        select.dispatchEvent(new Event('change'));
        document.getElementById('showLog').click();
        return true;
    })()""")
    wait_until(lambda: fits_viewport(child, "logChart"), "TDMS graph did not display the recording")
    assert evaluate(child, "document.getElementById('graphTab').getAttribute('aria-selected') === 'true'")
    screenshot(child, output / "native-tdms-graph.png")
    maximize(child, "Maximized TDMS")
    assert fits_viewport(child, "logSelection", "showLog", "graphTab", "tableTab",
                         "logChart", "logExcel", "logText", "closeTool")
    screenshot(child, output / "native-tdms-maximized.png")
    child.showNormal()
    evaluate(child, "document.getElementById('tableTab').click();true")
    assert evaluate(child, """document.getElementById('graphPanel').hidden &&
                              !document.getElementById('tablePanel').hidden &&
                              document.querySelectorAll('#logTable tbody tr').length === 4""")
    screenshot(child, output / "native-tdms-table.png")
    evaluate(child, rf"""(() => {{
        const endpoint = '/api/logs/{ident}/export/';
        window.exportCheck = null;
        Promise.all([
            fetch(endpoint + 'xlsx?channels=speed&count=4').then(response => response.arrayBuffer()),
            fetch(endpoint + 'txt?channels=speed&count=4').then(response => response.text())
        ]).then(([xlsx, txt]) => {{
            const signature = new Uint8Array(xlsx, 0, 2);
            window.exportCheck = signature[0] === 80 && signature[1] === 75 &&
                                 txt.trim().split(/\s+/).join(',') === 'speed,0.0,1.0,2.0,3.0';
        }}).catch(() => {{ window.exportCheck = false; }});
        return true;
    }})()""")
    wait_until(lambda: evaluate(child, "window.exportCheck !== null"), "TDMS export requests timed out")
    assert evaluate(child, "window.exportCheck === true"), "TDMS exports did not include the recorded values"
    close_tool(view, child)


def main():
    output = Path("qa-results")
    output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
        "DASHBOARD_DATA": temp,
        "DASHBOARD_BOOTSTRAP_PASSWORD": "native-test-password",
        "DASHBOARD_AUTO_COMMANDS": "0",
        "DASHBOARD_DB_BACKEND": "sqlite",
        "DASHBOARD_PROFILE": "seal-press-demo",
        "DASHBOARD_DATA_LAYOUT": "legacy",
        "DASHBOARD_IPC": "grpc",
    }), socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(128)
        port = listener.getsockname()[1]
        data_root = Path(temp) / "seal-press-demo"
        ctx = multiprocessing.get_context("spawn")
        stop, ready = ctx.Event(), ctx.Event()
        worker = ctx.Process(target=serve_backend, args=(listener, stop, ready))
        worker.start()
        listener.close()
        view = None
        try:
            if not ready.wait(45) or not worker.is_alive():
                raise RuntimeError("Independent backend unavailable")
            qt = QApplication([])
            splash = StartupSplash(load_profile(Path.cwd())["title"])
            splash.begin()
            splash.stage("Initializing application services…")
            labels = [label.text() for label in splash.findChildren(QLabel)]
            assert not any("simulat" in text.casefold() for text in labels), labels
            assert "DYNASPEDE" in labels and "Bearing Press Test Rig" in labels
            assert "Initializing application services…" in labels
            # Capture real native animation frames and verify the rail changes.
            pump_gui(150)
            first = splash.progress.grab().toImage()
            pump_gui(240)
            second = splash.progress.grab().toImage()
            assert first != second, "Startup loading rail did not animate"
            screenshot(splash, output / "native-splash.png")
            assert splash.progress.timer.isActive()
            view = DesktopWindow(port,standalone_tools=False)
            view.loadFinished.connect(lambda ok: print("NATIVE PAGE LOAD:", ok, view.url().path(), flush=True))
            view.page().renderProcessTerminated.connect(
                lambda status, code: print("NATIVE RENDERER TERMINATED:", status, code, flush=True))
            assert not view.windowIcon().isNull(), "Dashboard application icon missing"
            assert not view.windowIcon().pixmap(16, 16).isNull(), "Dashboard title-bar icon cannot render"
            view.resize(1280, 720)
            view.show()
            view.load(QUrl(f"http://127.0.0.1:{port}/"))
            wait_until(lambda: evaluate(view, "Boolean(document.getElementById('loginForm'))"), "Login page missing")
            wait_until(lambda: evaluate(view, """document.readyState === 'complete' &&
                       document.body.classList.contains('light') &&
                       Boolean(document.getElementById('showPassword')) &&
                       Boolean(document.querySelector('.login-company img')?.naturalWidth)"""),
                       "Clean light login did not finish loading")
            splash.close()
            assert not splash.progress.timer.isActive()
            wait_until(lambda: evaluate(view, "document.getElementById('loginRig').textContent === 'Bearing Press Test Rig'"), "Updated rig name missing on login")
            screenshot(view, output / "native-login.png")
            check_maximized_login(view, output)
            evaluate(view, "document.getElementById('loginPassword').value='native-test-password';document.getElementById('loginSubmit').click();true")
            # Hosted Windows Qt can take considerably longer than Chromium to
            # navigate, load ES modules, authenticate, and deliver its first
            # WebSocket message. Keep the live-feedback requirement unchanged.
            try:
                wait_until(lambda: evaluate(view, """location.pathname === '/' &&
                           document.readyState === 'complete' &&
                           Boolean(document.getElementById('metrics')?.children.length)"""),
                           "Native dashboard modules did not initialize", timeout=90)
                wait_until(lambda: evaluate(view, """document.getElementById('health')?.classList.contains('online') &&
                           document.getElementById('health')?.textContent.includes('PLC Online') &&
                           document.getElementById('status')?.textContent === 'MACHINE IDLE'"""),
                           "Native main window did not receive healthy idle telemetry", timeout=90)
                wait_until(lambda: qa_request(view, "/api/state")["read_healthy"],
                           "Backend PLC telemetry must also be fresh", timeout=30)
            except Exception:
                try:
                    ui = json.loads(evaluate(view, """JSON.stringify({
                        path:location.pathname, ready:document.readyState,
                        health:document.getElementById('health')?.textContent,
                        machine:document.getElementById('status')?.textContent,
                        error:document.getElementById('error')?.textContent,
                        cards:document.getElementById('metrics')?.children.length,
                        resources:performance.getEntriesByType('resource').map(r=>({
                            path:new URL(r.name).pathname, duration:Math.round(r.duration)
                        }))
                    })"""))
                    state = qa_request(view, "/api/state")
                    telegram = state["telegram"]
                    details = {"ui":ui, "backend":{"healthy":state["read_healthy"],
                        "plc_online":state["plc_online"], "error":state["error"],
                        "bench_status":telegram.get("bench_status"),
                        "connected":telegram.get("connected"),
                        "revision":telegram.get("revision"),
                        "poll_overruns":state["poll_overruns"], "poll_interval_ms":state["poll_interval_ms"]}}
                    print("NATIVE STARTUP DIAGNOSTICS:", json.dumps(details), flush=True)
                    (output / "native-startup-diagnostics.json").write_text(json.dumps(details, indent=2), encoding="utf8")
                except Exception as diagnostic_error:
                    print("Startup diagnostic capture failed:", diagnostic_error, flush=True)
                raise
            assert evaluate(view, "document.getElementById('operatorScreen').options.length") == 3
            assert evaluate(view, "document.getElementById('rigTitle').textContent") == "Bearing Press Test Rig"
            wait_until(lambda: evaluate(view, """document.getElementById('clientLogo').naturalWidth > 0 &&
                       !document.getElementById('clientLogo').hidden &&
                       document.getElementById('clientBrandText').hidden"""),
                       "SML Mahindra logo must replace the top-left text")
            # The current seal-press profile maps both load words. Check that
            # the readout matches the authoritative mapped telegram, not an
            # old expectation that all load channels are unmapped.
            load_keys = ("lh_servo_press_load", "rh_servo_press_load")
            state = qa_request(view, "/api/state")
            assert set(load_keys) <= state["telegram"]["mapped_tags"].keys(), "Default press load tags must be mapped"
            def load_readouts_match():
                telegram = qa_request(view, "/api/state")["telegram"]
                expected = {key: telegram.get(key) for key in load_keys}
                if any(value is None for value in expected.values()):
                    return False
                return evaluate(view, """Object.entries(%s).every(([key,value]) => {
                    const card = document.querySelector('[data-key="' + key + '"]');
                    const shown = card?.querySelector('.number')?.textContent;
                    const text = Number.isInteger(value) ? String(value) : value.toFixed(2);
                    return card?.lastElementChild.textContent === 'N' && shown === text;
                })""" % json.dumps(expected))
            wait_until(load_readouts_match, "Mapped servo load readouts must match live telegram values in N")
            assert evaluate(view, """document.querySelector('#pressTower [data-lamp="idle"]')
                       .getAttribute('aria-current') === 'true'"""), "Idle telegram must light Machine Idle"
            assert evaluate(view, "document.querySelector('#metrics [data-key=elapsed_ms]') === null")
            wait_until(lambda: evaluate(view, """(() => {
                const indicators = [...document.querySelectorAll('#overviewIO .overview-io-state, #pressIO .overview-io-state')];
                return indicators.length === 20 &&
                    indicators.every(el => el.dataset.state === 'unavailable');
            })()"""), "Mapped but unset demo DI/DO channels must be unavailable, not fabricated ON/OFF")
            # Exercise the native command on a real QWebEnginePage, not a JS bridge mock.
            child = open_tool(view, "popups")
            wait_until(lambda: evaluate(child, "document.getElementById('previewPopup')?.disabled === false"), "Popup configuration did not initialize")
            evaluate(child, "document.getElementById('previewPopup').click();true")
            wait_until(lambda: evaluate(child, "document.getElementById('instruction').open"), "Popup preview did not open")
            assert evaluate(child, "document.getElementById('popupStatus').textContent.includes('No PLC writes')")
            screenshot(child, output / "native-popup-preview.png")
            evaluate(child, "document.getElementById('closePreview').click();document.querySelector('[data-definition-view=content]').click();document.querySelector('[data-group=content] tbody button').click();document.getElementById('edit-type').value='image';document.getElementById('edit-type').dispatchEvent(new Event('change'));true")
            image_file = Path(output).resolve() / "media with space & plus+.png"
            image_file.write_bytes((Path(output)/"native-popup-preview.png").read_bytes())
            with patch("desktop.launch.QFileDialog.getOpenFileName",return_value=(str(image_file),"")) as picker:
                evaluate(child, "document.getElementById('browseMedia').click();true")
                wait_until(lambda: evaluate(child, "document.getElementById('edit-path')?.value") == str(image_file), "Native media browse did not return selected path")
                assert picker.call_count == 1
                assert "*.png" in picker.call_args.args[3]
            assert child.url().path() == "/tools/popups"
            # Reopen with an existing path containing spaces and URL punctuation.
            with patch("desktop.launch.QFileDialog.getOpenFileName",return_value=("","")) as picker:
                evaluate(child, "document.getElementById('browseMedia').click();true")
                wait_until(lambda: picker.call_count == 1, "Second media browse did not open")
                assert picker.call_args.args[2] == str(image_file.parent)
                wait_until(lambda: evaluate(child, "document.querySelector('.media-path-row').nextElementSibling.textContent") == "Selection cancelled.", "Cancel did not return")
            assert evaluate(child, "document.getElementById('edit-path').value") == str(image_file)
            evaluate(child, "document.getElementById('cancelEdit').click();true")
            # Save via the actual native window, confirm disk persistence and reopen.
            original = qa_request(child, "/api/popup-config")["popups"]
            evaluate(child, "document.getElementById('duplicatePopup').click();true")
            evaluate(child, "document.getElementById('edit-title').value='Native save verification';document.getElementById('applyDefinition').click();true")
            evaluate(child, "document.getElementById('savePopups').click();true")
            wait_until(lambda: evaluate(child, "document.getElementById('importStatus').dataset.state === 'ok' || document.getElementById('saveErrorDialog').open"), "Native popup save did not return")
            assert evaluate(child, "!document.getElementById('saveErrorDialog').open"), evaluate(child, "document.getElementById('saveErrorMessage').textContent")
            disk = json.loads((data_root / "settings.json").read_text(encoding="utf8"))
            assert len(disk["popups"]) == len(original)+1
            assert disk["popups"][-1]["title"] == "Native save verification"
            close_tool(view, child)
            child = open_tool(view, "popups")
            wait_until(lambda: evaluate(child, "document.getElementById('previewPopup')?.disabled === false"), "Saved popup configuration did not reopen")
            evaluate(child, "document.getElementById('popupList').selectedIndex=document.getElementById('popupList').options.length-1;document.getElementById('popupList').dispatchEvent(new Event('change'));true")
            assert evaluate(child, "document.getElementById('definitionTitle').textContent") == "Native save verification"
            evaluate(child, "document.getElementById('deletePopup').click();document.getElementById('confirmAction').click();document.getElementById('savePopups').click();true")
            wait_until(lambda: evaluate(child, "document.getElementById('importStatus').dataset.state === 'ok'"), "Native popup cleanup save failed")
            assert qa_request(child, "/api/popup-config")["popups"] == original
            close_tool(view, child)
            for width, height in ((1920, 1080), (1280, 720), (1024, 600)):
                view.setFixedSize(width, height)
                try:
                    wait_until(lambda: evaluate(view, f"Math.abs(innerWidth - {width}) <= 1 && "
                                                       f"Math.abs(innerHeight - {height}) <= 1"),
                               f"Main viewport did not resize to {width}x{height}", timeout=8)
                except RuntimeError as error:
                    actual = evaluate(view, "innerWidth + 'x' + innerHeight")
                    raise RuntimeError(f"{error}. Actual viewport: {actual}") from error
                fit = main_fit(view)
                screenshot(view, output / f"native-main-fit-{width}x{height}.png")
                assert_main_fit(fit, f"{width}x{height}")
            view.setFixedSize(1280, 720)
            screenshot(view, output / "native-main.png")
            view.setMinimumSize(0, 0)
            view.setMaximumSize(16777215, 16777215)
            maximize(view, "Maximized main")
            assert_main_fit(main_fit(view), "maximized Windows viewport")
            screenshot(view, output / "native-main-maximized.png")
            # Collect independent tool failures in one run. Never suppress a
            # failed section: the aggregate assertion still blocks release.
            failures = []
            def qualify(name, check):
                print("NATIVE QA START:", name, flush=True)
                try:
                    check()
                    print("NATIVE QA PASS:", name, flush=True)
                except Exception:
                    detail = traceback.format_exc()
                    failures.append({"section": name, "traceback": detail})
                    print("NATIVE QA FAIL:", name, detail, flush=True)
                    try:
                        screenshot(view, output / f"native-failure-{name}.png")
                        for index, window in enumerate(view.children_windows):
                            screenshot(window, output / f"native-failure-{name}-{index}.png")
                    except Exception as exc:
                        print("Failure capture:", exc, flush=True)
                finally:
                    for window in list(view.children_windows):
                        window.close()
                    wait_until(lambda: not view.children_windows, f"Could not close tools after {name}")

            def download_check():
                child = open_tool(view, "download")
                wait_until(lambda: evaluate(child, "document.getElementById('downloadRecipe')?.disabled === false"),
                           "Download controls did not initialize")
                # Compare against the current desktop policy and available work area.
                bounds = (view.screen() or qt.primaryScreen()).availableGeometry()
                width, height = TOOL_WINDOW_SIZES["/tools/download"]
                expected = (min(width, max(400, bounds.width()-32)),
                            min(height, max(300, bounds.height()-64)))
                assert child.isWindow()
                assert (child.width(), child.height()) == expected, (child.size(), expected)
                assert fits_viewport(child, "closeTool", "recipeName", "downloadLog", "downloadRecipe")
                # Setup and trip limits now use a single selection and source.
                assert evaluate(child, """(() => {
                    const setup = document.getElementById('dlSetup');
                    const label = setup?.closest('label');
                    return setup?.type === 'checkbox' && !setup.disabled &&
                        label?.getBoundingClientRect().height > 0 &&
                        label.textContent.includes('System Setup & Trip Limits') &&
                        !document.getElementById('tripOption') &&
                        !!document.getElementById('source_setup_trip');
                })()"""), "Combined setup/trip download controls must be visible and available"
                evaluate(child, "document.getElementById('configureSources').click();true")
                wait_until(lambda: evaluate(child, """document.getElementById('sourceDialog').open &&
                           document.getElementById('source_setup_trip').getBoundingClientRect().height > 0"""),
                           "Combined file configuration did not open")
                screenshot(child, output / "native-download-sources.png")
                evaluate(child, "document.getElementById('cancelSources').click();true")
                screenshot(child, output / "native-download.png")
                close_tool(view, child)
            qualify("overview-io", lambda: check_overview_io_bindings(view, output))
            qualify("main-controls", lambda: check_main_controls(view))
            qualify("settings", lambda: check_settings(view, output))
            qualify("download", download_check)
            qualify("tdms", lambda: check_tdms(view, output, data_root))
            (output / "native-sections.json").write_text(json.dumps(failures, indent=2), encoding="utf8")
            assert not failures, "Native QA failed sections: " + ", ".join(x["section"] for x in failures)
            evaluate(view, "document.getElementById('logout').click();true")
            wait_until(lambda: evaluate(view, "Boolean(document.getElementById('loginForm'))"),
                       "Logout did not return to the login screen")
            view.close()
            qt.processEvents()
        except Exception:
            if view is not None:
                try:
                    screenshot(view, output / "native-failure.png")
                    for index, child in enumerate(view.children_windows):
                        screenshot(child, output / f"native-child-failure-{index}.png")
                except Exception as capture_error:
                    print("Native failure screenshot unavailable:", capture_error)
            raise
        finally:
            if view is not None:
                view.close()
            stop.set()
            worker.join(timeout=45)
            if worker.is_alive():
                worker.terminate()
                worker.join(timeout=10)
                raise RuntimeError("Simulator shutdown did not finish")
            if worker.exitcode != 0:
                raise RuntimeError(f"Independent backend exited with code {worker.exitcode}")


if __name__ == "__main__":
    main()
