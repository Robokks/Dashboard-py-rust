"""Actual elapsed-time SIL endurance; isolated SQLite and compiled Rust simulator."""
import argparse, asyncio, json, os, tempfile, time
from pathlib import Path
import psutil

async def exercise(seconds):
    from desktop.app import Runtime
    r=Runtime()
    count=0
    peak=0
    started=time.monotonic()
    try:
        await r.start()
        for _ in range(100):
            if r.telegram.get("connected"):break
            await asyncio.sleep(.05)
        else:raise RuntimeError("Simulator not connected")
        started=time.monotonic()
        while time.monotonic()-started<seconds:
            async def act(name,**kwargs):
                await r.action({"action":name,**kwargs},"Endurance QA")
            await act("start")
            await act("request",command=1)
            await act("barcode",serial=f"END-{count:08d}",part="P",model="M")
            await act("request",command=2)
            await act("timestamp")
            uid=r.test["id"]
            await asyncio.sleep(.6)
            await act("request",command=6)
            await act("datalog")
            if r.telegram["pc_ack"]!=6:raise RuntimeError("ACK mismatch")
            await act("stop")
            record=await r.db(r.store.detail,uid)
            if len(record["report"])!=1 or not record["general"]["ended"]:
                raise RuntimeError("Incomplete or duplicate report")
            count+=1
            peak=max(peak,psutil.Process().memory_info().rss+psutil.Process(r.transport.process.pid).memory_info().rss)
            health=r.logger.status()
            if r.error or r.db_error or r.restarts or health["error"] or health["dropped"]:
                raise RuntimeError("Engine error, restart, or dropped log samples")
    finally:
        await r.close()
    health=r.logger.status()
    if health["error"] or health["dropped"] or not health["written"]:
        raise RuntimeError("Final logging verification failed")
    return {"ok":True,"requested_seconds":seconds,"elapsed_seconds":round(time.monotonic()-started,3),
            "cycles":count,"peak_rss_bytes":peak,"poll_overruns":r.poll_overruns,
            "logger_written":health["written"],"logger_dropped":health["dropped"],"ipc":r.transport.mode}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    duration=p.add_mutually_exclusive_group(required=True)
    duration.add_argument("--seconds",type=int)
    duration.add_argument("--hours",type=float)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    seconds=a.seconds if a.seconds is not None else a.hours*3600
    if not 1<=seconds<=168*3600:p.error("Duration must be 1 second to 168 hours")
    result={"ok":False}
    try:
        with tempfile.TemporaryDirectory(prefix="dashboard-endurance-") as temp:
            for key in ("DASHBOARD_DATABASE_URL","DASHBOARD_CORE","DASHBOARD_PROFILE_DIR"):
                os.environ.pop(key,None)
            os.environ.update(DASHBOARD_DATA=temp,DASHBOARD_PROFILE="seal-press-demo",
                              DASHBOARD_DB_BACKEND="sqlite",DASHBOARD_IPC="grpc",
                              DASHBOARD_AUTO_COMMANDS="0",DASHBOARD_BOOTSTRAP_PASSWORD="endurance-only-test")
            result=asyncio.run(exercise(seconds))
    except Exception as exc:
        result={"ok":False,"error":type(exc).__name__+": "+str(exc)}
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(result,indent=2),encoding="utf-8")
    print(json.dumps(result))
    return 0 if result["ok"] else 1

if __name__=="__main__":
    raise SystemExit(main())
