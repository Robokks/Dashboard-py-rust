"""Windows source-launch qualification, using real native WebEngine windows.

DevTools is enabled only in the isolated test processes via a temporary
sitecustomize module. No production command-line flags or auth hooks.
"""
import base64
import fnmatch
import json
import os
import socket
import subprocess
import sys
import threading
import time
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import psutil
from websocket import create_connection
from desktop.configuration.profile import load_profile
from desktop.security.auth import Accounts
from desktop.plc.plc_engineering import DEFAULT,save_connection
from desktop.plc.sim_plc import demo_map
from virtual_plc.server import Memory,Server

ROOT=Path(__file__).resolve().parents[1]
MODULES={"dashboard":"desktop.launch","report_viewer":"applications.report_viewer","data_viewer":"applications.data_viewer"}

def wait(check,description,timeout=35):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        value=check()
        if value:return value
        time.sleep(.1)
    raise AssertionError(description)

def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1",0));return s.getsockname()[1]

def pids(kind):
    module=MODULES[kind];result=[]
    for proc in psutil.process_iter(["pid","cmdline"]):
        args=proc.info.get("cmdline") or []
        if any(a=="-m" and i+1<len(args) and args[i+1]==module for i,a in enumerate(args)):result.append(proc.info["pid"])
    return sorted(result)

def stop(pid):
    try:
        proc=psutil.Process(pid);children=proc.children(recursive=True)
        for child in children:
            try:child.kill()
            except psutil.Error:pass
        proc.kill()
        proc.wait(timeout=8)
    except (psutil.NoSuchProcess,psutil.TimeoutExpired):pass

def debug_ready(number):
    try:
        with urlopen("http://127.0.0.1:"+str(number)+"/json/version",timeout=.3) as response:
            return bool(json.load(response).get("webSocketDebuggerUrl"))
    except (OSError,ValueError):return False

class NativePage:
    """Page-target CDP only; Qt lacks browser context management."""
    def __init__(self,target):
        self.ws=create_connection(target["webSocketDebuggerUrl"],timeout=12,suppress_origin=True)
        self.seq=0
    def call(self,method,params=None):
        self.seq+=1;ident=self.seq
        self.ws.send(json.dumps({"id":ident,"method":method,"params":params or {}}))
        while True:
            reply=json.loads(self.ws.recv())
            if reply.get("id")!=ident:continue
            if "error" in reply:raise RuntimeError(str(reply["error"]))
            return reply.get("result",{})
    def evaluate(self,expr):
        if expr.startswith("async()=>"):expr="("+expr+")()"
        try:r=self.call("Runtime.evaluate",{"expression":expr,"awaitPromise":True,"returnByValue":True})
        except RuntimeError as exc:
            if "context" in str(exc).lower():return None
            raise
        if "exceptionDetails" in r:return None
        return r.get("result",{}).get("value")
    @property
    def url(self):return self.evaluate("location.href") or ""
    def wait_for_url(self,pattern,timeout=30000):
        wait(lambda:fnmatch.fnmatch(self.url,pattern),"Expected "+pattern+", initial URL "+self.url,timeout/1000)
    def wait_for_function(self,expr,timeout=30000):
        wait(lambda:self.evaluate(expr),"Native page condition: "+expr,timeout/1000)
    def locator(self,selector):return NativeLocator(self,selector)
    def reload(self):self.call("Page.reload")
    def wait_for_timeout(self,ms):time.sleep(ms/1000)
    def screenshot(self,path):Path(path).write_bytes(base64.b64decode(self.call("Page.captureScreenshot",{"format":"png"})["data"]))
    def close(self):self.ws.close()

class NativeLocator:
    def __init__(self,page,selector):self.page=page;self.selector=selector
    def run(self,action):
        selector=json.dumps(self.selector)
        expr="(()=>{const e=document.querySelector("+selector+");if(!e||e.disabled||!e.getClientRects().length)return false;"+action+";return true})()"
        wait(lambda:self.page.evaluate(expr),"Native control unavailable: "+self.selector)
    def fill(self,value):
        self.run("e.focus();e.value="+json.dumps(value)+";e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}))")
    def click(self):self.run("e.click()")

def page_target(number):
    try:
        with urlopen("http://127.0.0.1:"+str(number)+"/json/list",timeout=.5) as response:
            return next((p for p in json.load(response) if p.get("type")=="page" and p.get("url","").startswith("http://127.0.0.1:")),None)
    except (OSError,ValueError):return None

def main():
    out=ROOT/"qa-results";out.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="native-session-qa-") as temp:
        root=Path(temp);profile=load_profile(ROOT,"seal-press-demo")
        data=root/"project";project=data/profile["id"];project.mkdir(parents=True)
        env=dict(os.environ,DASHBOARD_DATA=str(data),DASHBOARD_PROFILE=profile["id"],DASHBOARD_DB_BACKEND="sqlite",DASHBOARD_BOOTSTRAP_PASSWORD="native-test-password",DASHBOARD_AUTO_COMMANDS="0",QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu")
        env.pop("QTWEBENGINE_REMOTE_DEBUGGING",None)
        ports={}
        while len(ports)<len(MODULES):
            n=port()
            if n not in ports.values():ports[list(MODULES)[len(ports)]]=n
        hook=root/"hook";hook.mkdir()
        (hook/"sitecustomize.py").write_text("import os,sys\nports="+repr({MODULES[k]:v for k,v in ports.items()})+"\nfor module,port in ports.items():\n    if module in getattr(sys,'orig_argv',[]):\n        os.environ['QTWEBENGINE_REMOTE_DEBUGGING']='127.0.0.1:'+str(port)\n        break\n",encoding="utf8")
        env["PYTHONPATH"]=str(hook)+os.pathsep+str(ROOT)+os.pathsep+env.get("PYTHONPATH","")
        plc=Server(0,Memory(demo_map(profile)));worker=threading.Thread(target=plc.serve_forever,daemon=True);worker.start()
        cfg=deepcopy(DEFAULT);cfg.update(engine="virtual_slmp");cfg["slmp"]={"ip":"127.0.0.1","port":plc.server_address[1]}
        save_connection(project/"plc-connection.json",cfg)
        opened=[];logs=[];results=[]
        before={kind:set(pids(kind)) for kind in MODULES}
        def start(kind):
            log=(out/("native-"+kind+"-"+str(len(opened))+".log")).open("w",encoding="utf8");logs.append(log)
            process=subprocess.Popen([sys.executable,"-m",MODULES[kind]],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
            opened.append(process);return process
        def attach(kind):
            target=wait(lambda:page_target(ports[kind]),kind+" native DevTools page unavailable")
            page=NativePage(target)
            return None,page
        def me(page):
            return page.evaluate("async()=>{const r=await fetch('/api/me');return r.ok?await r.json():null}")
        def login(page,name="admin",password="native-test-password"):
            page.locator("#loginName").fill(name);page.locator("#loginPassword").fill(password);page.locator("#loginSubmit").click()
        def duplicate(kind):
            existing=set(pids(kind))-before[kind]
            assert len(existing)==1,(kind,existing)
            second=start(kind)
            assert second.wait(timeout=20)==0,(kind,"duplicate exit")
            assert set(pids(kind))-before[kind]==existing,(kind,"duplicate process")
            results.append(kind+" duplicate activation")
        def signed_in(page,kind):
            page.wait_for_url("**/tools/"+("reports" if kind=="report_viewer" else "logs"),timeout=30000)
            page.wait_for_function("document.querySelector('#closeTool')?.textContent==='Sign out'")
            assert me(page)["name"]=="admin"
        try:
            dashboard=start("dashboard")
            dbrowser,dpage=attach("dashboard")
            dpage.wait_for_url("**/login")
            login(dpage)
            dpage.wait_for_function("document.getElementById('health')?.textContent==='● PLC Online'",timeout=30000)
            assert me(dpage)["role"]=="Admin"
            duplicate("dashboard")
            dpage.locator('[data-tool="reports"]').click()
            rbrowser,rpage=attach("report_viewer");signed_in(rpage,"report_viewer")
            results.append("dashboard icon -> actual report viewer -> inherited login")
            rpage.screenshot(path=str(out/"native-report-inherited.png"))
            duplicate("report_viewer")
            rpage.locator("#closeTool").click();rpage.wait_for_url("**/login")
            assert me(rpage) is None
            rpage.reload();rpage.wait_for_url("**/login")
            duplicate("report_viewer")
            dpage.locator('[data-tool="reports"]').click()
            # A delayed activation or background auth check must not re-login.
            rpage.wait_for_timeout(5500)
            assert rpage.url.endswith("/login") and me(rpage) is None
            assert len(set(pids("report_viewer"))-before["report_viewer"])==1
            rpage.screenshot(path=str(out/"native-report-sticky-signout.png"))
            login(rpage);signed_in(rpage,"report_viewer")
            results.append("viewer signout stays signed out after reload, direct launch and dashboard icon; manual login works")
            dpage.locator('[data-tool="logs"]').click()
            lbrowser,lpage=attach("data_viewer");signed_in(lpage,"data_viewer");duplicate("data_viewer")
            lpage.screenshot(path=str(out/"native-data-inherited.png"))
            dpage.locator("#logout").click();dpage.wait_for_url("**/login")
            lpage.wait_for_url("**/login",timeout=20000)
            assert me(lpage) is None
            assert me(rpage)["name"]=="admin" # manually signed-in viewer is independent
            results.append("dashboard logout revokes inherited data viewer; manual report login survives")
            for pid in set(pids("report_viewer"))-before["report_viewer"]:stop(pid)
            wait(lambda:not(set(pids("report_viewer"))-before["report_viewer"]),"report process not closed")
            direct=start("report_viewer")
            sbrowser,spage=attach("report_viewer");spage.wait_for_url("**/login")
            assert me(spage) is None
            login(spage);signed_in(spage,"report_viewer")
            results.append("fresh standalone report launch without authenticated dashboard requires password")
            print("NATIVE SESSION QA PASSED: "+json.dumps(results),flush=True)
        finally:
            (out/"native-session-qualification.json").write_text(json.dumps({"completed_checks":results},indent=2),encoding="utf8")
            for kind in MODULES:
                for pid in set(pids(kind))-before[kind]:stop(pid)
            for proc in opened:
                if proc.poll() is None:proc.kill()
                proc.wait(timeout=8)
            for log in logs:log.close()
            plc.shutdown();plc.server_close();worker.join(5)

if __name__=="__main__":main()
