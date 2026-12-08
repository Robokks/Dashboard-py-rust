import asyncio
import struct
import pytest
from desktop.slmp import SLMP3E,SLMPError,request,ROUTE
from desktop.plc_transactions import plan_writes,write_verified
from desktop.plc_blocks import PlcReadPlan

def test_exact_binary_request():
    assert request("D1600",20).hex()=="500000ffff03000c00040001040000400600a81400"
    assert request("M10",3,(True,False,True)).hex().endswith("0a00009003001010")
    with pytest.raises(ValueError):request("D0",961)
    with pytest.raises(ValueError):request("D0",1,(True,))
    with pytest.raises(ValueError):SLMP3E("192.168.1.1",5000)

def test_tcp_batch_read_write_and_end_code():
    async def scenario():
        words={1500+i:65535 for i in range(50)}
        words[1549]=205
        words.update({1600+i:0 for i in range(20)})
        bits={}
        calls=[]
        async def server(reader,writer):
            try:
                while True:
                    head=await reader.readexactly(9)
                    assert head[:7]==b"\x50\x00"+ROUTE
                    body=await reader.readexactly(struct.unpack_from("<H",head,7)[0])
                    cmd,sub=struct.unpack_from("<HH",body,2)
                    start=int.from_bytes(body[6:9],"little");count=struct.unpack_from("<H",body,10)[0]
                    calls.append((cmd,sub,start,count))
                    end=0;payload=b""
                    if start==9999:end=0xC056
                    elif cmd==0x1401:
                        if sub==0:
                            for i,v in enumerate(struct.unpack(f"<{count}H",body[12:])):words[start+i]=v
                        else:
                            for i in range(count):bits[start+i]=bool((body[12+i//2]>>(4 if i%2==0 else 0))&15)
                    elif sub==0:
                        payload=struct.pack(f"<{count}H",*(words.get(start+i,0) for i in range(count)))
                    else:
                        payload=bytes((int(bits.get(start+i,False))<<4)|(int(bits.get(start+i+1,False)) if i+1<count else 0) for i in range(0,count,2))
                    response=b"\xD0\x00"+ROUTE+struct.pack("<HH",len(payload)+2,end)+payload
                    writer.write(response[:5]);await writer.drain();await asyncio.sleep(.001)
                    writer.write(response[5:]);await writer.drain()
            except (asyncio.IncompleteReadError,ConnectionError):pass
            finally:
                writer.close();await writer.wait_closed()
        listener=await asyncio.start_server(server,"127.0.0.1",0)
        port=listener.sockets[0].getsockname()[1]
        client=SLMP3E("127.0.0.1",port,allow_write=True)
        try:
            client.monitor.start()
            plan=PlcReadPlan({"telegram":{"start":"D1600","count":20,"word_order":"low_first","fields":[]},
                "fault":{"start":"D1500","count":50,"word_order":"low_first","fields":[{"name":"faults","address":"D1500","type":"int16","count":50}]}})
            assert client.last_response_tick is None
            assert (await plan.read(client.read_words))["faults"]==[-1]*49+[205]
            assert client.last_response_tick is not None
            assert calls==[(0x0401,0,1600,20),(0x0401,0,1500,50)]
            transfers=plan_writes([{"name":"cal","address":"D2000","type":"real32","count":2},{"name":"enable","address":"M100","type":"boolean","count":3}],{"cal":[1.25,2.5],"enable":[True,False,True]})
            await write_verified(transfers,client.write_block,client.read_block)
            assert calls[-4:]==[(0x1401,0,2000,4),(0x0401,0,2000,4),(0x1401,1,100,3),(0x0401,1,100,3)]
            with pytest.raises(SLMPError) as e:await client.read_block("D9999",1)
            assert e.value.code==0xC056 and client.writer is None
            assert client.last_response_tick is None
            assert await client.read_block("M100",3)==(True,False,True)
            trace=client.monitor.snapshot()
            tx=next(e for e in trace["events"] if e["direction"]=="TX")
            assert tx["hex"]==request("D1600",20).hex(" ").upper()
            assert tx["message"]=="Read D1600 [20]"
            rx=next(e for e in trace["events"] if e["direction"]=="RX")
            assert rx["end_code"]=="0x0000" and rx["transaction"]==tx["transaction"]
            assert any(e["end_code"]=="0xC056" for e in trace["events"])
            assert trace["errors"]==1
            assert trace["tx_frames"]==len(calls)
            client.monitor.stop();n=len(client.monitor.events)
            await client.read_block("D1600",1)
            assert len(client.monitor.events)==n
        finally:
            await client.close();listener.close();await listener.wait_closed()
    asyncio.run(scenario())

def test_timeout_does_not_retry_write():
    async def scenario():
        requests=[]
        finished=asyncio.Event()
        async def server(reader,writer):
            try:
                head=await reader.readexactly(9)
                requests.append(await reader.readexactly(struct.unpack_from("<H",head,7)[0]))
                await reader.read()
            finally:
                writer.close();await writer.wait_closed();finished.set()
        listener=await asyncio.start_server(server,"127.0.0.1",0)
        client=SLMP3E("127.0.0.1",listener.sockets[0].getsockname()[1],timeout=.1,allow_write=True)
        try:
            with pytest.raises(TimeoutError):await client.write_block("D2000",(1,))
            assert len(requests)==1 and client.writer is None
            assert client.last_response_tick is None
            await asyncio.wait_for(finished.wait(),1)
        finally:
            await client.close();listener.close();await listener.wait_closed()
    asyncio.run(scenario())

def test_physical_io_frames_and_write_rejection():
    assert request("X10",32).hex().endswith("01001000009c2000")
    assert request("Y0",3).hex().endswith("01000000009d0300")
    for dev in ("X","Y"):
        with pytest.raises(PermissionError):request(dev+"0",1,(True,))
        client=SLMP3E("127.0.0.1",5000,allow_write=True)
        with pytest.raises(PermissionError):asyncio.run(client.write_block(dev+"0",(True,)))
