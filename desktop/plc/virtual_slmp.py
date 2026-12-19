"""Dashboard-side client. No simulator control RPCs; all I/O uses SLMP TCP."""
from .slmp import SLMP3E
from .sim_plc import CONTROL,FLAGS
from .plc_blocks import WIDTHS,address

class VirtualTransport:
    mode="SLMP TCP (virtual PLC)"
    broken=False
    process=None
    def __init__(self,host,port,timeout):
        self.client=SLMP3E(host,port,timeout,allow_write=True)
        self.cache={}
    async def start(self,binary=None):pass
    async def close(self):await self.client.close()
    async def exchange(self,action,plc):
        if action["action"] not in ("poll","ack","fault_ack"):
            raise ValueError("Use the separate Virtual PLC application for machine controls")
        # Existing demo controls occupy canonical words; map-dependent I/O ranges
        # share this cache and only additional points are requested.
        raw=await self.client.read_block("D1600",200)
        faults=await self.client.read_block("D1500",50)
        cache={("D",1600+i):v for i,v in enumerate(raw)}
        cache.update({("D",1500+i):v for i,v in enumerate(faults)})
        points=set(plc.plan.analog.points)
        for p in plc.report_plans:points.update(("D",address(p.start)+i) for i in range(p.count))
        cache=await plc.plan.digital.acquire_cache(self.client.read_block,cache,points)
        snapshot={"telegram_words":list(raw),"fault_words":list(faults),"faults":[v if v<32768 else v-65536 for v in faults]}
        for name,(offset,kind) in CONTROL.items():
            v=sum(raw[offset+i]<<(16*i) for i in range(WIDTHS[kind]))
            if name in FLAGS:
                if v not in (0,1):raise ValueError("Invalid control flag")
                v=bool(v)
            snapshot[name]=v
        self.cache=cache
        plc.memory.update(cache)
        result=plc.decode(snapshot)
        plc.digital_cache=plc.plan.digital.decode(cache,snapshot["connected"])
        plc.analog_cache=plc.plan.analog.decode(cache,snapshot["connected"])
        result.update(digital_io=plc.digital_cache,analog_io=plc.analog_cache,io={**plc.digital_cache,**plc.analog_cache})
        return result
