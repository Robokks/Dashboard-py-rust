"""Playwright functional GUI smoke. Real Rust simulator, isolated local data."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import urllib.request
from playwright.sync_api import sync_playwright

def main():
    output=Path("qa-results");output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        env={**os.environ,"DASHBOARD_DATA":temp,"DASHBOARD_BOOTSTRAP_PASSWORD":"gui-test-password"}
        server=subprocess.Popen([sys.executable,"-m","uvicorn","desktop.app:app","--host","127.0.0.1","--port","18765"],env=env)
        try:
            for _ in range(150):
                try:
                    urllib.request.urlopen("http://127.0.0.1:18765/",timeout=1).close();break
                except OSError:
                    if server.poll() is not None:raise RuntimeError("Backend exited")
                    time.sleep(.2)
            else:raise RuntimeError("Backend not ready")
            with sync_playwright() as p:
                browser=p.chromium.launch()
                page=browser.new_page(viewport={"width":1440,"height":900})
                errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
                page.goto("http://127.0.0.1:18765/")
                page.locator("#loginPassword").fill("gui-test-password")
                page.locator("#loginSubmit").click()
                page.wait_for_function("document.getElementById('health').textContent.includes('online')")
                page.screenshot(path=str(output/"01-main.png"))
                for screen in ("trend","digital","diag","settings","reports","logs","users"):
                    page.locator('[data-page="'+screen+'"]').click()
                    page.wait_for_timeout(300)
                    assert page.locator("#"+screen).is_visible()
                    page.screenshot(path=str(output/(screen+".png")))
                page.locator('[data-page="main"]').click()
                page.locator('[data-act="start"]').click()
                page.locator('[data-act="request"][data-command="1"]').click()
                page.locator("#barcode").wait_for(state="visible")
                page.locator("#part").fill("P")
                page.locator("#serial").fill("GUI-001")
                page.locator("#model").fill("M")
                page.locator("#submit").click()
                page.locator("#barcode").wait_for(state="hidden")
                page.locator('[data-act="request"][data-command="2"]').click()
                page.locator('[data-act="timestamp"]').click()
                page.locator('[data-act="request"][data-command="6"]').click()
                page.locator('[data-act="datalog"]').click()
                page.locator('[data-act="stop"]').click()
                page.locator('[data-page="reports"]').click()
                page.locator("#reportRepeat option").first.wait_for(state="attached")
                page.locator("#displayReport").click()
                page.wait_for_function("document.getElementById('generalReport').textContent.includes('GUI-001')")
                page.screenshot(path=str(output/"report-populated.png"))
                page.set_viewport_size({"width":1280,"height":720})
                page.locator("#theme").click()
                page.screenshot(path=str(output/"light-1280.png"))
                assert not errors,errors
                browser.close()
        finally:
            server.terminate()
            try:server.wait(timeout=15)
            except subprocess.TimeoutExpired:server.kill();server.wait()
if __name__=="__main__":main()
