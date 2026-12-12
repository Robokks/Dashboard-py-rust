"""Run an isolated smoke test using the actual installed executable and Rust child."""
import asyncio
import json
import os
import tempfile
from pathlib import Path

async def check():
    from .app import Runtime
    runtime=Runtime()
    try:
        await runtime.start()
        for _ in range(100):
            if runtime.telegram.get("connected"):break
            await asyncio.sleep(.05)
        else:raise RuntimeError("Packaged simulator did not connect")
        await runtime.action({"action":"download","recipe":"DEMO","groups":["profile","setup","calibration","trip_limits"]},"QA")
        await runtime.action({"action":"start"},"QA")
        await runtime.action({"action":"request","command":1},"QA")
        await runtime.action({"action":"barcode","serial":"PACKAGED-QA","part":"P","model":"M"},"QA")
        await runtime.action({"action":"request","command":2},"QA")
        await runtime.action({"action":"timestamp"},"QA")
        uid=runtime.test["id"]
        await runtime.action({"action":"request","command":6},"QA")
        await runtime.action({"action":"datalog"},"QA")
        if runtime.telegram["pc_ack"]!=6:raise RuntimeError("Packaged ACK failed")
        if len((await runtime.db(runtime.store.detail,uid))["report"])!=1:raise RuntimeError("Packaged report failed")
        await runtime.action({"action":"stop"},"QA")
        return {"ok":True,"ipc":runtime.transport.mode,"profile":runtime.profile["id"],"report_count":1}
    finally:await runtime.close()

def run(destination):
    result={"ok":False}
    try:
        with tempfile.TemporaryDirectory(prefix="dashboard-package-qa-") as temp:
            for name in ("DASHBOARD_CORE","DASHBOARD_DATABASE_URL","DASHBOARD_PROFILE_DIR","DASHBOARD_VIRTUAL_PLC"):
                os.environ.pop(name,None)
            os.environ.update(DASHBOARD_DATA=temp,DASHBOARD_PROFILE="seal-press-demo",
                DASHBOARD_DB_BACKEND="sqlite",DASHBOARD_IPC="grpc",DASHBOARD_AUTO_COMMANDS="0",
                DASHBOARD_BOOTSTRAP_PASSWORD="package-test-password")
            result=asyncio.run(check())
    except Exception as exc:result={"ok":False,"error":type(exc).__name__+": "+str(exc)}
    Path(destination).write_text(json.dumps(result),encoding="utf8")
    return 0 if result["ok"] else 1
