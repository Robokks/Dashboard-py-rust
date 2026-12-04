import asyncio
import threading
import pytest
from pathlib import Path
from desktop.profile import load_profile
from desktop.sim_plc import SimPLC,demo_map
from desktop.virtual_slmp import VirtualTransport
from virtual_plc.server import Memory,Server

def test_live_tcp_and_ack_and_disconnect():
    mapping=demo_map(load_profile(Path(__file__).resolve().parents[1]))
    memory=Memory(mapping);server=Server(0,memory)
    worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
    async def run():
        plc=SimPLC(mapping);transport=VirtualTransport("127.0.0.1",server.server_address[1],.5);plc.wire=transport.client
        try:
            memory.edit("Telegram","lh_servo_position",42.5)
            memory.edit("DI","LH SERVO HOME",True)
            memory.machine(True);memory.request(1)
            snapshot=await transport.exchange({"action":"poll"},plc)
            assert snapshot["lh_servo_position"]==42.5
            assert snapshot["pc_command"]==1 and snapshot["sequence_on"]
            assert any(r["name"]=="LH SERVO HOME" and r["value"] for r in snapshot["io"]["DI"])
            await plc.events({"pc_ack":1})
            snapshot=await transport.exchange({"action":"poll"},plc)
            assert snapshot["pc_command"]==0 and snapshot["pc_ack"]==1
            await plc.heartbeat(1000)
            assert memory.read("D",2567,1)==(1000,)
            await plc.download({"profile":[1000,200]},["profile"])
            assert memory.read("D",2000,4)==(1000,0,200,0)
            memory.online=False
            with pytest.raises((OSError,EOFError,asyncio.IncompleteReadError)):await transport.exchange({"action":"poll"},plc)
            memory.online=True
            assert (await transport.exchange({"action":"poll"},plc))["connected"]
        finally:await transport.close()
    try:asyncio.run(run())
    finally:server.shutdown();server.server_close();worker.join()
