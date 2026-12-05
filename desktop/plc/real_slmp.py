"""Read actual configured PLC ranges. Hardware writes are initially disabled."""
import asyncio
from copy import deepcopy
from .sim_plc import SimPLC,GROUPS,CONTROL,FLAGS,RESERVED,SIGNALS
from .tag_editor import compile_map
from .plc_blocks import address,WIDTHS
from .plc_transactions import split_address
from .slmp import SLMP3E

REQUIRED={"sequence_on","bench_status","machine_mode","step","heartbeat","pc_command","pc_ack","request_id","popup_id","interlock_id"}
EVENTS={"pc_heartbeat","pc_ack","serial","part","model","timestamp","fault_reset"}

class RealPLC(SimPLC):
    real=True
    def __init__(self,mapping):
        self.mapping=deepcopy(mapping);self.plan=compile_map(mapping,partial=True)
        self.memory={};self.write_guard=None;self.wire=None;self.wire_failure=None
        self.digital_cache=self.plan.digital.decode({},False);self.analog_cache=self.plan.analog.decode({},False)
        self.last_transfers=[];self.report_plans=self.compile_reports();self.aliases={}
        for row in self.mapping["rows"]:
            if row["sheet"]!="Telegram":continue
            name=row["name"];source=row["source"] or name
            if name in RESERVED or source in RESERVED:raise ValueError("Reserved Telegram binding")
            if source in self.aliases:raise ValueError("Duplicate Telegram source binding: "+source)
            self.aliases[source]=name
        self.validate_write_ranges()
    def validate_write_ranges(self):
        read_points=set(self.plan.analog.points)
        for p in (self.plan.telegram,self.plan.fault,*self.report_plans):
            if p is None:continue
            read_points.update(("D",address(p.start)+i) for i in range(p.count))
        for c in self.plan.digital.channels:read_points.add((c.device,c.point))
        for dev,start,count in self.plan.digital.arrays.values():read_points.update((dev,start+i) for i in range(count))
        occupied=set();events=set()
        for r in self.mapping["rows"]:
            if r["sheet"] not in (*GROUPS.values(),"PCWrite"):continue
            dev,start=split_address(r["address"]);kind=r["type"];n=r["count"]
            if (dev=="M")!=(kind=="boolean"):raise ValueError("M bits require Boolean; D words require numeric/string")
            length=(n+1)//2 if kind=="string" else n*WIDTHS.get(kind,1)
            if not 1<=length<=960 or start+length>1<<24:raise ValueError("Invalid write field range")
            keys={(dev,start+i) for i in range(length)}
            if occupied & keys or read_points & keys:raise ValueError("PC write overlaps a read range or another write field: "+r["address"])
            occupied.update(keys)
            if r["sheet"]=="PCWrite":
                source=r["source"] or r["name"]
                if source in events:raise ValueError("Duplicate PC write binding")
                events.add(source)
                if source in ("pc_heartbeat","pc_ack") and (dev,kind,n)!=("D","uint16",1):raise ValueError(source+" requires D UINT16 count 1")
    def commissioning_errors(self):
        missing=REQUIRED-set(self.aliases)
        errors=["Missing Telegram bindings: "+", ".join(sorted(missing))] if missing else []
        if self.plan.fault is None:errors.append("Fault array is not configured")
        fields={r["source"] or r["name"]:r for r in self.mapping["rows"] if r["sheet"]=="PCWrite"}
        absent=EVENTS-set(fields)
        if absent:errors.append("Missing PCWrite bindings: "+", ".join(sorted(absent)))
        for source in REQUIRED & self.aliases.keys():
            field=next(f for f in self.plan.telegram.fields if f.name==self.aliases[source])
            if field.count!=1 or field.kind=="real32":errors.append("Invalid scalar control binding: "+source)
        for source in ("serial","part","model","timestamp"):
            if source in fields and fields[source]["type"]!="string":errors.append(source+" requires configured ASCII string field")
        if "fault_reset" in fields and (fields["fault_reset"]["type"],fields["fault_reset"]["count"])!=("boolean",1):errors.append("fault_reset requires scalar M Boolean")
        return errors
    def prepare_events(self,values):
        result=super().prepare_events(values)
        if len(result)!=len(values):raise ValueError("Missing configured PC write event")
        return result
    def report(self,snapshot):
        return {k:v for p in self.report_plans for k,v in p.decode([self.memory["D",address(p.start)+i] for i in range(p.count)]).items()}

class RealTransport:
    mode="SLMP TCP (real PLC)"
    broken=False
    process=None
    def __init__(self,host,port,timeout):
        self.client=SLMP3E(host,port,timeout,allow_write=False,physical=True)
        self.revision=0;self.lock=asyncio.Lock()
    async def start(self,binary=None):pass
    async def close(self):await self.client.close()
    async def exchange(self,action,plc):
        if action["action"] not in ("poll","ack","fault_ack"):raise ValueError("Machine control is owned by physical PLC")
        async with self.lock:
            plan=plc.plan
            words=await self.client.read_block(plan.telegram.start,plan.telegram.count) if plan.telegram else ()
            faults=await self.client.read_block(plan.fault.start,plan.fault.count) if plan.fault else ()
            decoded=plan.decode(words,faults)
            cache={}
            for block,raw in ((plan.telegram,words),(plan.fault,faults)):
                if block:cache.update({("D",address(block.start)+i):v for i,v in enumerate(raw)})
            points=set(plan.analog.points)
            for p in plc.report_plans:points.update(("D",address(p.start)+i) for i in range(p.count))
            cache=await plan.digital.acquire_cache(self.client.read_block,cache,points)
            values={**decoded,**{k:decoded[n] for k,n in plc.aliases.items()}}
            for k in FLAGS:
                if k in values:
                    if type(values[k]) is not int or values[k] not in (0,1):raise ValueError("Invalid PLC Boolean flag: "+k)
                    values[k]=bool(values[k])
            # No configured reads: establish TCP only, without probing an invented register.
            data_available=bool(cache)
            if not data_available:await self.client.connect()
            connected=values.get("connected",True)
            self.revision+=1;plc.memory=cache
            plc.digital_cache=plan.digital.decode(cache,data_available)
            plc.analog_cache=plan.analog.decode(cache,data_available)
            return {**{k:None for k in SIGNALS|CONTROL.keys()},**values,
                    "connected":connected,"plc_ready_flag":values.get("connected"),"tcp_connected":True,"data_available":data_available,
                    "faults_available":plan.fault is not None,"revision":self.revision,"telegram_words":list(words),"fault_words":list(faults),
                    "mapped_tags":values,"digital_io":plc.digital_cache,"analog_io":plc.analog_cache,
                    "io":{**plc.digital_cache,**plc.analog_cache}}
