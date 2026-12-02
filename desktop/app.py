"""Simulator orchestration and read-only monitoring API; no real PLC credentials."""
import asyncio,os,sys,uuid
from pathlib import Path
from contextlib import asynccontextmanager
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI,HTTPException,WebSocket,WebSocketDisconnect
from fastapi.responses import FileResponse
from .profile import load_profile
from .storage import open_storage
from fastapi.staticfiles import StaticFiles
from .transport import Transport
from .probes import Probes
ROOT=Path(getattr(sys,"_MEIPASS",Path(__file__).resolve().parents[1]))
class Runtime:
    def __init__(self):
        self.transport=Transport();self.probes=Probes();self.lock=asyncio.Lock()
        self.dbpool=ThreadPoolExecutor(max_workers=1);self.session=uuid.uuid4().hex
        self.telegram={};self.test=None;self.barcode=None;self.faults=set();self.error=None
        self.profile=load_profile(ROOT)
        self.backend=os.getenv("DASHBOARD_DB_BACKEND","sqlite").lower()
    async def db(self,fn,*args):
        with self.probes.measure("Database","DB."+fn.__name__.upper(),self.key()):
            return await asyncio.get_running_loop().run_in_executor(self.dbpool,fn,*args)
    def key(self):return self.session+":"+str(self.telegram.get("request_id",0))
    async def start(self):
        data=Path(os.getenv("DASHBOARD_DATA",str(Path.home()/".dashboard-sim")));data.mkdir(parents=True,exist_ok=True)
        data=data/self.profile["id"];data.mkdir(parents=True,exist_ok=True)
        self.store=await self.db(open_storage,data/"sim.sqlite",self.backend)
        binary="dashboard-core.exe" if os.name=="nt" else "dashboard-core"
        default=ROOT/("bin" if getattr(sys,"frozen",False) else "core/target/release")/binary
        await self.transport.start(os.getenv("DASHBOARD_CORE",str(default)))
        self.task=asyncio.create_task(self.poll())
    async def exchange(self,action):
        """Capture telemetry at a named probe point; store only complete responses."""
        with self.probes.measure("PLC","PLC."+action["action"].upper(),self.key()):
            self.telegram=await self.transport.exchange(action)
        return self.telegram
    async def poll(self):
        while True:
            try:
                async with self.lock:
                    s=await self.exchange({"action":"poll","dt_ms":self.profile["poll_ms"]})
                    if s["connected"]:
                        active={x for x in s["faults"] if x!=-1}
                        for fid in active-self.faults:await self.db(self.store.fault,fid,s.copy())
                        self.faults=active
                    self.error=None
            except asyncio.CancelledError:raise
            except Exception as e:self.error=str(e)
            await asyncio.sleep(self.profile["poll_ms"]/1000)
    async def action(self,a):
        """Validate the active request and perform commit-before-ACK."""
        async with self.lock:
            name=a.get("action")
            s=self.telegram
            if name in {"barcode","timestamp","datalog"}:
                expected={"barcode":1,"timestamp":2,"datalog":6}[name]
                if not s.get("connected") or not s.get("sequence_on") or s.get("bench_status")==2 or s.get("pc_command")!=expected:raise ValueError("No matching active request")
                if name=="barcode":
                    serial=str(a.get("serial","")).strip()
                    if not serial or len(serial)>100:raise ValueError("Invalid serial")
                    self.barcode=(serial,str(a.get("part","")),str(a.get("model","")))
                elif name=="timestamp":
                    if not self.barcode:raise ValueError("Barcode not completed")
                    self.test=await self.db(self.store.register,self.key(),*self.barcode)
                else:
                    if not self.test:raise ValueError("Master record required")
                    await self.db(self.store.report,self.key(),self.test["id"],s.copy())
                await self.exchange({"action":"ack","command":expected,"request_id":s["request_id"]})
            elif name in {"start","stop","fault","clear_fault","connect","request","popup","interlock","fault_ack"}:
                await self.exchange(a)
                if name in {"start","stop"}:
                    if self.test:await self.db(self.store.end,self.test["id"])
                    self.test=None;self.barcode=None
                if name=="fault":self.barcode=None
            else:raise ValueError("Unsupported simulator action")
    def state(self):
        return {"mode":"SIMULATION ONLY","database_backend":self.backend,"profile_id":self.profile["id"],"telegram":self.telegram,"test":self.test,"probes":self.probes.snapshot(),"error":self.error}
    async def close(self):
        self.task.cancel()
        try:await self.task
        except asyncio.CancelledError:pass
        await self.transport.close();await self.db(self.store.close);self.dbpool.shutdown()
@asynccontextmanager
async def lifespan(app):
    app.state.runtime=Runtime();await app.state.runtime.start()
    try:yield
    finally:await app.state.runtime.close()
app=FastAPI(lifespan=lifespan)
app.mount("/assets",StaticFiles(directory=ROOT/"frontend"),name="assets")
@app.get("/api/profile")
async def profile():return app.state.runtime.profile
@app.get("/")
def index():return FileResponse(ROOT/"frontend/index.html")
@app.get("/api/state")
async def state():return app.state.runtime.state()
@app.post("/api/sim")
async def action(a:dict):
    try:await app.state.runtime.action(a);return app.state.runtime.state()
    except (ValueError,RuntimeError) as e:raise HTTPException(409,str(e))
@app.get("/api/reports")
async def reports():
    r=app.state.runtime;return await r.db(r.store.history)
@app.get("/api/reports/{uid}")
async def detail(uid:str):
    r=app.state.runtime;data=await r.db(r.store.detail,uid)
    if data is None:raise HTTPException(404,"Not found")
    return data
@app.websocket("/ws")
async def stream(ws:WebSocket):
    await ws.accept();r=app.state.runtime
    try:
        while True:
            with r.probes.measure("Display","UI.STREAM",r.key()):await ws.send_json(r.state())
            await asyncio.sleep(r.profile["screen_ms"]/1000)
    except (WebSocketDisconnect,RuntimeError):pass
